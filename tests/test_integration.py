"""Live loopback integration with ephemeral identities and a real audio conversion."""

import asyncio
import ipaddress
import ssl
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import imageio_ffmpeg  # type: ignore[import-untyped]
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from grizzlycloud.api import create_app
from grizzlycloud.service import Service
from grizzlycloud.tls import listen, server_context

HOST = "127.0.0.1"
RUID = "cdab98feefcdab89"


def _identity(folder: Path, label: str) -> tuple[Path, Path]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, label)])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(minutes=30))
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(HOST))]),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    public = folder / (label + ".pem")
    private = folder / (label + ".key")
    public.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    private.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return public, private


def test_mislabeled_der_server_key_and_device_leaf(tmp_path: Path) -> None:
    cert, key = _identity(tmp_path, "server")
    device, _ = _identity(tmp_path, "device")
    original = serialization.load_pem_private_key(key.read_bytes(), password=None)
    raw = original.private_bytes(
        serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    exported = tmp_path / "export.pem"
    exported.write_bytes(raw)
    trust = tmp_path / "client.der"
    trust.write_bytes(
        x509.load_pem_x509_certificate(device.read_bytes()).public_bytes(serialization.Encoding.DER)
    )
    ctx = server_context(cert, exported, trust)
    assert ctx.verify_mode == ssl.CERT_REQUIRED
    assert ctx.cert_store_stats()["x509"] == 1
    assert exported.read_bytes() == raw
    with pytest.raises(ssl.SSLError):
        server_context(device, exported, trust)


def _tone(path: Path) -> bytes:
    subprocess.run(
        [
            imageio_ffmpeg.get_ffmpeg_exe(),
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=523:duration=1.5",
            str(path),
        ],
        check=True,
    )
    return path.read_bytes()


@pytest.mark.parametrize("ext", [".wav", ".flac", ".m4a", ".mp3", ".ogg", ".opus"])
async def test_audio_upload_and_decode(tmp_path: Path, ext: str) -> None:
    service = Service(tmp_path)
    await service.start()
    try:
        transport = httpx.ASGITransport(app=create_app(service))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as api:
            name = "tone" + ext
            raw = _tone(tmp_path / name)
            created = await api.post("/api/media", files={"file": (name, raw)})
            assert created.status_code == 201, created.text
            item = created.json()
            audio = await api.get(f"/api/media/{item['id']}/audio")
            assert audio.content[4096:4100] == b"OggS"
            assert len(audio.content) == item["size"] - 4096
            pcm = await asyncio.to_thread(
                subprocess.check_output,
                [
                    imageio_ffmpeg.get_ffmpeg_exe(),
                    "-v",
                    "error",
                    "-xerror",
                    "-i",
                    "pipe:0",
                    "-f",
                    "s16le",
                    "pipe:1",
                ],
                input=audio.content,
            )
            assert abs(len(pcm) - 288000) < 8000 and any(pcm)
            if ext == ".wav":
                assert len(pcm) == 288000
                bad = await api.post("/api/media", files={"file": ("bad.wav", b"invalid")})
                assert bad.status_code == 422
    finally:
        await service.close()


async def _telemetry(port: int, client: ssl.SSLContext, service: Service) -> None:
    reader, writer = await asyncio.open_connection(HOST, port, ssl=client)
    tag = bytes.fromhex(
        "12 1c 09 0100000000000000 10 01 18 00 20 0f 28 b343 32 08 fe98abcd89abcdef"
    )
    play = bytes.fromhex("1a 07 0d 01000000 10 0c")
    stream = b"".join(len(p).to_bytes(4, "big") + p for p in (tag, play))
    async with service.subscribe() as queue:
        for part in (stream[:1], stream[1:3], stream[3:9], stream[9:]):
            writer.write(part)
            await writer.drain()
            await asyncio.sleep(0.01)
        first = await asyncio.wait_for(queue.get(), 3)
        second = await asyncio.wait_for(queue.get(), 3)
        assert first.kind == "tag.valid" and first.ruid == RUID
        assert second.kind == "playback.started" and second.box == first.box
    writer.write(bytes(4))
    await writer.drain()
    assert await asyncio.wait_for(reader.read(1), 3) == b""
    writer.close()
    await writer.wait_closed()


async def test_device_session(tmp_path: Path) -> None:
    cert, key = _identity(tmp_path, "server")
    device, device_key = _identity(tmp_path, "speaker")
    context = server_context(cert, key, device)
    client = ssl.create_default_context(cafile=str(cert))
    client.maximum_version = ssl.TLSVersion.TLSv1_2
    client.set_ciphers("ECDHE-RSA-AES128-SHA256")
    service = Service(tmp_path)
    await service.start()
    try:
        transport = httpx.ASGITransport(app=create_app(service))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as api:
            content = _tone(tmp_path / "tone.wav")
            media = (await api.post("/api/media", files={"file": ("tone.wav", content)})).json()
            tag = await api.put("/api/tags/" + RUID, json={"media_id": media["id"]})
            assert tag.json()["uid"] == "89ABCDEFFE98ABCD"
        item = await service.resolve(RUID)
        assert item
        expected = item.path.read_bytes()
        async with listen(service, context, HOST, 0) as listener:
            assert (await service.state()).device is not None
            port = listener.sockets[0].getsockname()[1]  # type: ignore[attr-defined]
            with pytest.raises(
                (ssl.SSLError, ConnectionError, OSError, asyncio.IncompleteReadError)
            ):
                reader, writer = await asyncio.open_connection(HOST, port, ssl=client)
                try:
                    await asyncio.wait_for(reader.readexactly(1), 2)
                finally:
                    writer.close()
            report = service.boxes.diagnostics
            assert report.authenticated == 0
            assert report.tls_rejections == 1
            assert report.last_tls_error == "PEER_DID_NOT_RETURN_A_CERTIFICATE"
            assert report.rejected_signature is None
            client.load_cert_chain(device, device_key)
            url = f"https://{HOST}:{port}"
            headers = {"Authorization": "BD " + "0" * 64}
            async with httpx.AsyncClient(
                base_url=url, verify=client, trust_env=False, headers=headers
            ) as box:
                assert (await box.get("/v1/time")).content.isdigit()
                assert (await box.get("/api/state")).status_code == 404
                inv = bytes.fromhex("0a0e09" + RUID + "1500000000")
                fresh = await box.post("/v1/freshness-check", content=inv)
                assert fresh.content.startswith(bytes.fromhex("09" + RUID))
                path = "/v2/content/" + RUID
                async with box.stream("GET", path) as initial:
                    assert initial.status_code == 200
                    first = await anext(initial.aiter_bytes(chunk_size=4096))
                    assert first == expected[:4096]
                resume = await box.get(
                    path, headers={"Range": "bytes=4096-", "If-Range": str(item.audio_id)}
                )
                assert resume.status_code == 206 and first + resume.content == expected
                claim = await box.get("/v1/claim/" + RUID)
                assert claim.status_code == 204
                assert claim.extensions["network_stream"] is resume.extensions["network_stream"]
            await _telemetry(port, client, service)
            assert report.authenticated > 0
            if hasattr(context, "_msg_callback"):
                assert report.last_client_signature in {
                    f"RSA-PSS / SHA-{size}" for size in (256, 384, 512)
                } | {f"RSA PKCS#1 / SHA-{size}" for size in (256, 384, 512)}
            assert report.tls_rejections == 1
            assert report.rejected_signature is None
            state = await service.state()
            assert len(state.boxes) == len(state.tags) == 1
            assert state.boxes[0].online and state.tags[0].media_id == media["id"]
    finally:
        await service.close()
