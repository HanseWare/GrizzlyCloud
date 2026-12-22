"""Round-trip generated music through jobs, catalog and real FFmpeg decoding."""

import asyncio
import io
import itertools
import math
import socket
import ssl
import struct
import subprocess
import wave
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import aiohttp
import imageio_ffmpeg  # type: ignore[import-untyped]
import pytest
from aiohttp.abc import ResolveResult
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from grizzlycloud import media_api, media_jobs, media_radio
from grizzlycloud.api import create_app
from grizzlycloud.service import Service
from grizzlycloud.taf import InvalidTaf, timing
from httpx import ASGITransport, AsyncClient
from PIL import Image, PngImagePlugin


def _tone(hz: int, length: int = 48000) -> bytes:
    data = io.BytesIO()
    with wave.open(data, "wb") as w:
        w.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
        table = b"".join(
            struct.pack("<h", int(math.sin(i * math.tau * hz / 48000) * 16000))
            for i in range(48000)
        )
        w.writeframes((table * (1 + length // 48000))[: length * 2])
    return data.getvalue()


def _ffmpeg(source: bytes, *options: str) -> bytes:
    return subprocess.run(
        [
            imageio_ffmpeg.get_ffmpeg_exe(),
            "-v",
            "error",
            "-nostdin",
            "-i",
            "pipe:0",
            *options,
            "pipe:1",
        ],
        input=source,
        capture_output=True,
        check=True,
        timeout=30,
    ).stdout


async def _finish(api: AsyncClient, job: dict[str, Any]) -> dict[str, Any]:
    progress = job["progress"]
    async with asyncio.timeout(30):
        while job["status"] in {"queued", "running"}:
            await asyncio.sleep(0.01)
            job = (await api.get("/api/jobs/" + job["id"])).json()
            assert progress <= job["progress"] <= 100
            progress = job["progress"]
    return job


async def _upload(api: AsyncClient, name: str, data: bytes) -> str:
    response = await api.post("/api/jobs/upload", files={"file": (name, data)})
    assert response.status_code == 202
    job = await _finish(api, response.json())
    assert job["status"] == "completed" and job["progress"] == 100, job
    return str(job["media_id"])


@pytest.fixture
async def service(tmp_path: Path) -> AsyncIterator[Service]:
    library = Service(tmp_path)
    await library.start()
    try:
        yield library
    finally:
        await library.close()


@pytest.fixture
async def api(service: Service) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(
        transport=ASGITransport(app=create_app(service)), base_url="http://localhost"
    ) as client:
        yield client


@pytest.mark.parametrize("kind", ["playlist", "audiobook"])
async def test_chapter_order_and_opus_timing(api: AsyncClient, service: Service, kind: str) -> None:
    a = await _upload(api, "first.WAV", _tone(440))
    b = await _upload(api, "second.wav", _tone(880))
    spec = {"title": "Journey", "kind": kind, "media_ids": [b, a, b]}
    response = await api.post("/api/jobs/playlist", json=spec)
    assert response.status_code == 202
    job = await _finish(api, response.json())
    assert job["status"] == "completed", job
    key = job["media_id"]
    compiled = await service.media(key)
    assert compiled and compiled.chapters == 3
    info = timing(compiled.path)
    # First block holds 11 frames after headers, then 13 frames per block.
    assert info.starts == (0, 11 * 960 - 312 + 4 * 12480, 11 * 960 - 312 + 8 * 12480)
    assert info.duration == info.starts[-1] + 48000
    details = (await api.get(f"/api/media/{key}/details")).json()
    assert details["kind"] == kind
    assert [c["media_id"] for c in details["chapters"]] == [b, a, b]
    assert [c["start_ms"] for c in details["chapters"]] == [round(t / 48) for t in info.starts]
    assert details["duration_ms"] == round(info.duration / 48)
    audio = (await api.get(f"/api/media/{key}/audio")).content
    raw = _ffmpeg(audio, "-ac", "1", "-ar", "48000", "-f", "s16le")
    assert len(raw) == info.duration * 2
    # Count positive zero crossings in the middle half-second of each sine.
    for start, expected in zip(info.starts, [440, 220, 440], strict=True):
        samples = struct.unpack_from("<24000h", raw, (start + 12000) * 2)
        crossings = sum(x < 0 <= y for x, y in itertools.pairwise(samples))
        assert abs(crossings - expected) < 3
    assert (await api.get("/api/media/details")).json()[key] == details
    assert (await api.get("/api/jobs")).json()[0] == job
    uploaded = await _upload(api, "book.taf", compiled.path.read_bytes())
    assert uploaded == key
    assert (await api.get(f"/api/media/{key}/details")).json() == details


async def test_catalog_tags_cover_and_restart(api: AsyncClient, service: Service) -> None:
    music = _ffmpeg(
        _tone(330),
        "-metadata",
        "title=Episode",
        "-metadata",
        "artist=Group",
        "-metadata",
        "album=Collection",
        "-f",
        "flac",
    )
    key = await _upload(api, "local.flac", music)
    media = await service.media(key)
    assert media and media.title == "Episode"
    url = f"/api/media/{key}"
    details = (await api.get(url + "/details")).json()
    assert details["duration_ms"] == 1000
    assert details["album"] == "Collection" and details["artist"] == "Group"
    assert details["cover_url"] is None
    assert (
        await api.patch(url + "/details", json={"chapter_titles": ["A", "B"]})
    ).status_code == 422
    edits = {"artist": " Artist ", "album": "Book", "chapter_titles": ["Part one"]}
    response = await api.patch(url + "/details", json=edits)
    assert response.status_code == 200 and response.json()["artist"] == "Artist"
    assert response.json()["chapters"][0]["title"] == "Part one"
    draft = io.BytesIO()
    notes = PngImagePlugin.PngInfo()
    notes.add_text("author", "not-for-export")
    Image.new("RGBA", (1400, 700), "magenta").save(draft, format="PNG", pnginfo=notes)
    result = await api.put(url + "/cover", files={"file": ("poster.png", draft.getvalue())})
    assert result.status_code == 200
    art_url = result.json()["cover_url"]
    cover = await api.get(art_url)
    assert cover.headers["Content-Type"] == "image/jpeg"
    assert b"not-for-export" not in cover.content
    assert Image.open(io.BytesIO(cover.content)).size == (1200, 600)
    bad = await api.put(url + "/cover", files={"file": ("art.png", b"<svg/>")})
    assert bad.status_code == 422 and (await api.get(art_url)).content == cover.content
    await service.close()
    await service.start()
    assert (await api.get(url + "/details")).json() == result.json()
    backup = await media_api.export_catalog(service)
    media_api.validate_catalog(backup)
    with pytest.raises(ValueError):
        media_api.validate_catalog({"../not-an-id": backup[key]})
    await media_api.remove_details(service, key)
    assert (await api.get(art_url)).status_code == 404
    await media_api.import_catalog(service, backup, set())
    assert not await media_api.export_catalog(service)
    path = service.data_dir / "covers" / (key + ".jpg")
    path.write_bytes(b"bad")
    with pytest.raises(ValueError):
        await media_api.import_catalog(service, backup, {key})
    path.write_bytes(cover.content)
    await media_api.import_catalog(service, backup, {key})
    assert (await api.get(url + "/details")).json() == result.json()
    assert (await api.delete(url + "/cover")).json()["cover_url"] is None
    assert (await api.get(art_url)).status_code == 404


async def test_job_validation_and_failure(api: AsyncClient) -> None:
    assert (await api.get("/api/jobs/missing")).status_code == 404
    assert (await api.delete("/api/jobs/missing")).status_code == 404
    for ids, code in [
        ([], 422),
        (["https://example.invalid/track"], 422),
        (["0" * 64], 404),
        (["0" * 64] * 100, 422),
    ]:
        response = await api.post("/api/jobs/playlist", json={"title": "Test", "media_ids": ids})
        assert response.status_code == code
    # No playlist or embedded external source is passed to the FFmpeg auto-demuxer.
    text = b"#EXTM3U\nhttps://example.invalid/list\n"
    for filename in ["test.m3u", "test.mp3", "test.taf", "test.m4a"]:
        response = await api.post("/api/jobs/upload", files={"file": (filename, text)})
        if filename.endswith(".m3u"):
            assert response.status_code == 422
        else:
            assert response.status_code == 202
            job = await _finish(api, response.json())
            assert job["status"] == "failed" and job["media_id"] is None
            assert "example.invalid" not in job["error"]
    assert (await api.get("/api/state")).json()["media"] == []


async def test_cancellation_and_queue(api: AsyncClient, service: Service) -> None:
    data = _tone(200)
    async with service._encoder:
        a = (await api.post("/api/jobs/upload", files={"file": ("a.wav", data)})).json()
        b = (await api.post("/api/jobs/upload", files={"file": ("b.wav", data)})).json()
        async with asyncio.timeout(2):
            while (await api.get("/api/jobs/" + a["id"])).json()["status"] == "queued":
                await asyncio.sleep(0.01)
        assert (await api.get("/api/jobs/" + b["id"])).json()["status"] == "queued"
        for job in (a, b):
            cancelled = await api.delete("/api/jobs/" + job["id"])
            assert cancelled.json()["status"] == "cancelled"
    await media_api.shutdown(service)
    assert (await api.get("/api/state")).json()["media"] == []
    assert len([e for e in (await service.state()).events if e.kind == "job.cancelled"]) == 2


@pytest.mark.parametrize(
    "address",
    [
        "http://station.example/music",
        "https://127.0.0.1/stream",
        "https://[::1]",
        "https://host.localhost/radio",
        "https://user:pass@radio.example/live",
        "https://audio.example:8443/path",
        "file:///station.mp3",
        "https://other.invalid/#hidden",
        "https://radio.example/\\music",
        "https://radio.example/\t",
    ],
)
async def test_invalid_stations(api: AsyncClient, address: str) -> None:
    result = await api.post(
        "/api/jobs/radio", json={"title": "Radio", "url": address, "seconds": 5}
    )
    assert result.status_code == 422
    assert (await api.get("/api/jobs")).json() == []


async def test_reject_mixed_dns_results(monkeypatch: pytest.MonkeyPatch) -> None:
    async def resolve(*args: object) -> list[ResolveResult]:
        return [_address("1.1.1.1", 443), _address("192.168.0.1", 443)]

    monkeypatch.setattr(aiohttp.ThreadedResolver, "resolve", resolve)
    with pytest.raises(InvalidTaf):
        await media_radio.PublicResolver().resolve("test.invalid", 443)


def _address(ip: str, port: int) -> ResolveResult:
    return ResolveResult(
        hostname="test.invalid",
        host=ip,
        port=port,
        family=socket.AF_INET,
        proto=socket.IPPROTO_TCP,
        flags=0,
    )


def _tls(tmp: Path) -> tuple[ssl.SSLContext, ssl.SSLContext]:
    # Trust a temporary certificate for the generated loopback station only.
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test.invalid")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(hours=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("test.invalid")]), False)
        .sign(key, hashes.SHA256())
    )
    certificate, keyfile = tmp / "station.crt", tmp / "station.key"
    certificate.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    keyfile.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(certificate, keyfile)
    client = ssl.create_default_context(cafile=str(certificate))
    return server, client


async def test_verified_local_radio(
    api: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only override the connector's DNS and trust store. No external traffic."""
    server, client = _tls(tmp_path)
    mp3 = _ffmpeg(_tone(550, 7 * 48000), "-f", "mp3")
    paths: list[str] = []
    ready = asyncio.Event()
    closed = asyncio.Event()

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        request = await reader.readuntil(b"\r\n\r\n")
        path = request.split(b" ")[1].decode()
        paths.append(path)
        if path.startswith("/audio"):
            header = b"HTTP/1.1 200 OK\r\nContent-Type: audio/mpeg\r\n"
        elif path == "/redirect":
            header = b"HTTP/1.1 302 Found\r\nLocation: https://test.invalid/audio\r\n"
        else:
            header = b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n"
        packet = mp3 if path != "/audio-invalid" else b"invalid" * 1000
        writer.write(header + b"Connection: close\r\n\r\n" + packet)
        await writer.drain()
        if path == "/audio-live":
            ready.set()
            await asyncio.wait_for(reader.read(), timeout=5)
            closed.set()
        writer.close()

    async with await asyncio.start_server(serve, "127.0.0.1", 0, ssl=server) as listener:
        local_port = listener.sockets[0].getsockname()[1]

        class Resolver(aiohttp.ThreadedResolver):
            async def resolve(
                self,
                host: str,
                port: int = 0,
                family: socket.AddressFamily = socket.AF_INET,
                **kwargs: object,
            ) -> list[ResolveResult]:
                assert host == "test.invalid"
                return [_address("127.0.0.1", local_port)]

        def local() -> aiohttp.TCPConnector:
            return aiohttp.TCPConnector(resolver=Resolver(), ssl=client, use_dns_cache=False)

        monkeypatch.setattr(media_radio, "_connector", local)
        for path in ["/audio?key=private-value", "/redirect", "/html"]:
            spec = {"title": "Station", "url": "https://test.invalid" + path, "seconds": 5}
            response = await api.post("/api/jobs/radio", json=spec)
            assert response.status_code == 202
            job = await _finish(api, response.json())
            if path.startswith("/audio"):
                assert job["status"] == "completed", job
                details = (await api.get(f"/api/media/{job['media_id']}/details")).json()
                assert details["kind"] == "radio"
                assert details["duration_ms"] == 5000
            else:
                assert job["status"] == "failed"
        assert paths == ["/audio?key=private-value", "/redirect", "/html"]
        for path, code in [
            ("/audio?key=private-value", 200),
            ("/redirect", 502),
            ("/html", 502),
            ("/audio-invalid", 502),
        ]:
            ticket = await api.post("/api/radio/live", json={"url": "https://test.invalid" + path})
            assert ticket.status_code == 201 and "private-value" not in ticket.text
            stream_url = ticket.json()["stream_url"]
            stream = await api.get(stream_url, headers={"Range": "bytes=0-"})
            assert stream.status_code == code
            if code == 200:
                assert stream.headers["content-type"] == "audio/mpeg"
                assert not stream.content.startswith(b"ID3")
                assert len(_ffmpeg(stream.content, "-f", "s16le")) > 7 * 48000 * 2
            assert (await api.get(stream_url)).status_code == 410
            assert (await api.delete(stream_url)).status_code == 204
        assert paths[3:] == ["/audio?key=private-value", "/redirect", "/html", "/audio-invalid"]
        ticket = await api.post("/api/radio/live", json={"url": "https://test.invalid/audio-live"})
        url = ticket.json()["stream_url"]
        playing = asyncio.create_task(api.get(url))
        await asyncio.wait_for(ready.wait(), timeout=3)
        await asyncio.sleep(0.1)
        assert not playing.done()
        assert (await api.delete(url)).status_code == 204
        result = await asyncio.wait_for(playing, timeout=3)
        assert result.status_code == 200 and result.content
        await asyncio.wait_for(closed.wait(), timeout=3)
    assert "private-value" not in (await api.get("/api/state")).text
    assert "private-value" not in (await api.get("/api/jobs")).text


async def test_live_station_limits(api: AsyncClient) -> None:
    for value in ["file:///radio.mp3", "https://127.0.0.1/data", "https://host.localhost/abc"]:
        assert (await api.post("/api/radio/live", json={"url": value})).status_code == 422
    spec = {"url": "https://test.invalid/audio"}
    tickets = [(await api.post("/api/radio/live", json=spec)).json() for _ in range(3)]
    assert (await api.post("/api/radio/live", json=spec)).status_code == 429
    for ticket in tickets:
        stream_url = ticket["stream_url"]
        assert ticket["expires_in"] == 3600
        assert (
            await api.get(stream_url, headers={"Sec-Fetch-Site": "cross-site"})
        ).status_code == 403
        assert (await api.delete(stream_url)).status_code == 204
        assert (await api.get(stream_url)).status_code == 410


async def test_revision_preserves_metadata_and_switches_tags(
    api: AsyncClient, service: Service
) -> None:
    first = await _upload(api, "A.wav", _tone(123))
    second = await _upload(api, "B.wav", _tone(321))
    data: dict[str, Any] = {"title": "Original", "media_ids": [first, second, first]}

    async def compile_job() -> str:
        response = await api.post("/api/jobs/playlist", json=data)
        assert response.status_code == 202
        job = await _finish(api, response.json())
        assert job["status"] == "completed", job
        return str(job["media_id"])

    old = await compile_job()
    art = io.BytesIO()
    Image.new("RGB", (60, 60), "cyan").save(art, format="PNG")
    cover = await api.put(f"/api/media/{old}/cover", files={"file": ("a.png", art.getvalue())})
    assert cover.status_code == 200
    labels = {"artist": "Group", "album": "Series", "chapter_titles": ["First", "Other", "Reprise"]}
    assert (await api.patch(f"/api/media/{old}/details", json=labels)).status_code == 200
    tags = ["abcd000010000000", "abcd000020000000"]
    for tag in tags:
        assert (await api.put("/api/tags/" + tag, json={"media_id": old})).status_code == 200
    data.update(title="Revised", media_ids=[first, first, second], replace_media_id=first)
    assert (await api.post("/api/jobs/playlist", json=data)).status_code == 422
    data["replace_media_id"] = "0" * 64
    assert (await api.post("/api/jobs/playlist", json=data)).status_code == 404
    assert set(await service.audio_ids()) == set(tags)
    data["replace_media_id"] = old
    revised = await compile_job()
    assert revised != old and await service.media(old)
    assert all(t.media_id == revised for t in (await service.state()).tags)
    details = (await api.get(f"/api/media/{revised}/details")).json()
    assert details["artist"] == "Group" and details["album"] == "Series"
    assert [chapter["title"] for chapter in details["chapters"]] == ["First", "Reprise", "Other"]
    assert (await api.get(details["cover_url"])).content == (
        await api.get(cover.json()["cover_url"])
    ).content
    assert await compile_job() == revised


async def test_jobs_survive_restart_without_retry(api: AsyncClient, service: Service) -> None:
    key = await _upload(api, "A.wav", _tone(200))
    await service.close()
    # Simulate the only durable part of interrupted work. No input URL is stored.
    partial = media_jobs.Job(title="Interrupted", kind="radio", status="running")
    await media_jobs._store(service, partial)
    await service.start()
    jobs = (await api.get("/api/jobs")).json()
    assert jobs[0]["id"] == partial.id and jobs[0]["status"] == "cancelled"
    assert jobs[1]["media_id"] == key and jobs[1]["status"] == "completed"
    assert await _upload(api, "B.wav", _tone(330)) != key
