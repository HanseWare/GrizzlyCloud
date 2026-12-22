"""Emulate the CC3200, which can only sign its TLS 1.2 CertificateVerify with RSA/SHA-1."""

import asyncio
import shutil
import ssl
from pathlib import Path

import pytest
from grizzlycloud.service import Service
from grizzlycloud.tls import listen, server_context
from test_integration import HOST, _identity

OPENSSL = shutil.which("openssl")


async def _speaker(port: int, cert: Path, key: Path) -> bytes:
    """Offer the usual algorithms but sign with SHA-1. Python's ssl module cannot do this."""
    assert OPENSSL
    process = await asyncio.create_subprocess_exec(
        *(OPENSSL, "s_client", "-connect", f"{HOST}:{port}", "-quiet", "-tls1_2", "-noservername"),
        *("-cert", str(cert), "-key", str(key)),
        *("-client_sigalgs", "RSA+SHA1", "-cipher", "DEFAULT@SECLEVEL=0"),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    request = b"GET /v1/time HTTP/1.1\r\nHost: box\r\nConnection: close\r\n\r\n"
    try:
        output, _ = await asyncio.wait_for(process.communicate(request), 15)
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    return output


@pytest.mark.skipif(OPENSSL is None, reason="Requires the openssl command")
async def test_sha1_handshake_signature_still_requires_trusted_device(tmp_path: Path) -> None:
    cert, key = _identity(tmp_path, "server")
    device, device_key = _identity(tmp_path, "speaker")
    stranger, stranger_key = _identity(tmp_path, "stranger")
    context = server_context(cert, key, device)
    service = Service(tmp_path)
    await service.start()
    try:
        async with listen(service, context, HOST, 0) as listener:
            port = listener.sockets[0].getsockname()[1]  # type: ignore[attr-defined]
            report = service.boxes.diagnostics

            reply = await _speaker(port, device, device_key)
            assert report.last_tls_error is None
            assert reply.startswith(b"HTTP/1.1 200")
            assert report.authenticated == 1
            if hasattr(context, "_msg_callback"):
                assert report.last_client_signature == "RSA PKCS#1 / SHA-1"

            assert await _speaker(port, stranger, stranger_key) == b""
            assert report.authenticated == 1
            assert report.tls_rejections == 1
            assert report.last_tls_error == "CERTIFICATE_VERIFY_FAILED"
    finally:
        await service.close()


def test_legacy_policy_keeps_ciphers_and_mutual_tls(tmp_path: Path) -> None:
    cert, key = _identity(tmp_path, "server")
    device, _ = _identity(tmp_path, "speaker")
    context = server_context(cert, key, device)
    default = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    assert [c["name"] for c in context.get_ciphers()] == [c["name"] for c in default.get_ciphers()]
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.minimum_version == ssl.TLSVersion.TLSv1_2
    assert default.security_level == 2 and context.security_level == 0
