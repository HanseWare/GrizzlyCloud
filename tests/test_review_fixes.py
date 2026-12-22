"""Regressions for archive limits, import failures and access control."""

import asyncio
import io
import ssl
import struct
import tracemalloc
import zlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from grizzlycloud import archive, plugins
from grizzlycloud.service import Service
from grizzlycloud.tls import _acceptable, listen, server_context
from test_integration import HOST, _identity
from test_management import bundle, sample, started


def _leaf(folder: Path, bits: int) -> tuple[Path, Path]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=bits)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "weak")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(7)
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(minutes=30))
        .sign(key, hashes.SHA256())
    )
    public, private = folder / "weak.pem", folder / "weak.key"
    public.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    private.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return public, private


async def _ask(
    port: int,
    identity: tuple[Path, Path] | None,
    request: bytes = b"GET /v1/time HTTP/1.1\r\nHost: box\r\n\r\n",
    version: ssl.TLSVersion = ssl.TLSVersion.TLSv1_2,
) -> bytes:
    client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    client.check_hostname = False
    client.verify_mode = ssl.CERT_NONE
    client.set_ciphers("DEFAULT:@SECLEVEL=0")
    client.minimum_version = client.maximum_version = version
    if identity:
        client.load_cert_chain(*identity)
    try:
        reader, writer = await asyncio.open_connection(HOST, port, ssl=client)
        try:
            writer.write(request)
            return await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)
        finally:
            writer.close()
    except (OSError, asyncio.IncompleteReadError):
        return b""


async def test_device_port_refuses_everything_but_strong_tls12_clients(tmp_path: Path) -> None:
    server = _identity(tmp_path, "server")
    good, weak = _identity(tmp_path, "good"), _leaf(tmp_path, 1024)
    trust = tmp_path / "trust.pem"
    trust.write_bytes(good[0].read_bytes() + weak[0].read_bytes())
    service = Service(tmp_path / "data")
    await service.start()
    try:
        async with listen(service, server_context(*server, trust), HOST, 0) as listener:
            port = listener.sockets[0].getsockname()[1]  # type: ignore[attr-defined]
            info = service.boxes.diagnostics
            assert (await _ask(port, good)).startswith(b"HTTP/1.1 200")
            assert await _ask(port, None) == b""
            assert await _ask(port, None, b"\0\0\0\x01\0") == b""
            assert await _ask(port, good, version=ssl.TLSVersion.TLSv1_3) == b""
            assert info.authenticated == 1 and info.rtnl_frames == 0
            assert await _ask(port, weak) == b""
            assert info.authenticated == 1
            assert info.last_tls_error == "WEAK_DEVICE_CERTIFICATE"
    finally:
        await service.close()


def test_md5_signature_is_weak(tmp_path: Path) -> None:
    leaf = x509.load_pem_x509_certificate(_identity(tmp_path, "md5")[0].read_bytes())
    der = leaf.public_bytes(serialization.Encoding.DER)
    assert _acceptable(der)
    # Rewrite sha256WithRSAEncryption to md5WithRSAEncryption in both places.
    sha256, md5 = (bytes.fromhex("2a864886f70d0101" + last) for last in ("0b", "04"))
    assert der.count(sha256) == 2
    assert not _acceptable(der.replace(sha256, md5))
    assert not _acceptable(b"garbage")


async def test_error_replies_use_the_speaker_header_style(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server, good = _identity(tmp_path, "server"), _identity(tmp_path, "good")
    service = Service(tmp_path / "data")
    await service.start()
    try:
        async with listen(service, server_context(*server, good[0]), HOST, 0) as listener:
            port = listener.sockets[0].getsockname()[1]  # type: ignore[attr-defined]
            size = 128 * 1024 + 1
            head = f"POST /v1/cloud-reset HTTP/1.1\r\nHost: box\r\nContent-Length: {size}\r\n\r\n"
            replies = {413: await _ask(port, good, head.encode() + bytes(size))}

            async def fail(*_: object, **__: object) -> None:
                raise RuntimeError

            with monkeypatch.context() as patch:
                patch.setattr(service, "record", fail)
                replies[500] = await _ask(port, good)
            # The connection is accepted, then access is withdrawn.
            allowed = service.boxes.allowed
            answers = iter([True, False])
            monkeypatch.setattr(service.boxes, "allowed", lambda box: next(answers, allowed(box)))
            replies[403] = await _ask(port, good)
        for status, reply in replies.items():
            lines = reply.split(b"\r\n")
            assert lines[0].startswith(b"HTTP/1.1 %d" % status), reply
            names = [line.split(b":")[0] for line in lines[1:] if line]
            assert all(name == name.title() for name in names), reply
            assert lines.count(b"Connection: close") == 1, reply
    finally:
        await service.close()


def _bomb(name: str, extra: dict[str, bytes], size: int) -> bytes:
    """A member that inflates to size but declares ten bytes, with a matching checksum."""
    out = io.BytesIO()
    with ZipFile(out, "w", ZIP_DEFLATED) as package:
        for key, value in extra.items():
            package.writestr(key, value)
        package.writestr(name, bytes(size))
        entry = package.getinfo(name)
        real = struct.pack("<L", entry.CRC)
    raw = out.getvalue()
    start = raw.index(b"PK\x01\x02")
    directory = raw[start:].replace(real, struct.pack("<L", zlib.crc32(bytes(10))))
    return raw[:start] + directory.replace(struct.pack("<L", size), struct.pack("<L", 10))


def test_declared_zip_size_bounds_memory() -> None:
    size = 40 * 1024 * 1024
    manifest = b'{"pluginName":"x","version":"1"}'
    package = _bomb("app.js", {"plugin.json": manifest, "index.html": b"<p>x</p>"}, size)
    library = _bomb("manifest.json", {}, size)
    tracemalloc.start()
    try:
        plugins.read_package(package, launch=True)
        with ZipFile(io.BytesIO(library)) as source:
            entry = source.getinfo("manifest.json")
            assert entry.file_size == 10
            assert archive.read_member(source, entry) == bytes(10)
        assert tracemalloc.get_traced_memory()[1] < 4 * 1024 * 1024
    finally:
        tracemalloc.stop()
    # A wrong checksum is still detected.
    broken = bytearray(bundle({"a": b"hello"}))
    broken[broken.index(b"PK\x01\x02") + 16] ^= 1
    with ZipFile(io.BytesIO(bytes(broken))) as source, pytest.raises(BadZipFile):
        archive.read_member(source, source.infolist()[0])


async def test_failed_restore_removes_its_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = bundle({"library/story.taf": sample()})
    url, body = "/api/import/teddycloud?preview=false", {"file": ("a.zip", raw)}
    async with started(tmp_path) as (service, client):

        async def fail(*_: object) -> None:
            raise ValueError

        with monkeypatch.context() as patch:
            patch.setattr(archive.archive_folders.Plan, "apply", fail)
            assert (await client.post(url, files=body)).status_code >= 400
        assert not list(service._files.glob("*.taf"))
        assert not (await client.get("/api/state")).json()["media"]
        assert (await client.post(url, files=body)).status_code == 200
        assert len(list(service._files.glob("*.taf"))) == 1
