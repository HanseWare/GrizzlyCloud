"""A new installation creates its own CA, offers ca.der and serves a speaker that trusts it."""

import asyncio
import ssl
import sys
from pathlib import Path

import httpx
import pytest
from cryptography import x509
from grizzlycloud import __main__ as cli
from grizzlycloud import authority, certificates
from grizzlycloud.api import create_app
from grizzlycloud.service import Service
from grizzlycloud.tls import listen, server_context
from test_integration import HOST, _identity


def test_created_once_and_never_replaced(tmp_path: Path) -> None:
    folder = tmp_path / "data" / "device-certs"
    files = authority.ensure(folder)
    before = {path.name: path.read_bytes() for path in folder.iterdir()}
    assert set(before) == {"ca.pem", "ca.der", "ca-key.pem", "server.pem", "server-key.pem"}
    ca = x509.load_der_x509_certificate(before["ca.der"])
    assert ca.not_valid_before_utc.year == 2015 and ca.not_valid_after_utc.year == 2040
    assert authority.ensure(folder) == files
    files.key.unlink()
    with pytest.raises(authority.AuthorityError):
        authority.ensure(folder)
    del before["server-key.pem"]
    assert {path.name: path.read_bytes() for path in folder.iterdir()} == before
    assert [path.name for path in folder.parent.iterdir()] == ["device-certs"]


async def test_download_and_mutual_tls(tmp_path: Path) -> None:
    files = authority.ensure(tmp_path / "device-certs")
    device, device_key = _identity(tmp_path, "speaker")
    service = Service(tmp_path / "data")
    await service.start()
    try:
        certificates.configure(service, cert=files.cert, key=files.key, chain=files.ca)
        transport = httpx.ASGITransport(app=create_app(service))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as api:
            reply = await api.get("/api/certificates")
            assert "PRIVATE" not in reply.text and reply.json()["key_check"] == "match"
            chain = next(c for c in reply.json()["configured"] if c["role"] == "chain")
            assert chain["ca"] and not chain["may_provision"]
            saved = await api.get(f"/api/certificates/{chain['fingerprint']}/der")
            assert saved.content == files.ca_der.read_bytes()
            assert 'filename="ca.der"' in saved.headers["content-disposition"]
        client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        client.check_hostname = False
        client.maximum_version = ssl.TLSVersion.TLSv1_2
        client.load_verify_locations(cadata=saved.content)
        client.load_cert_chain(device, device_key)
        context = server_context(files.cert, files.key, device, files.ca)
        async with listen(service, context, HOST, 0) as listener:
            port = listener.sockets[0].getsockname()[1]  # type: ignore[attr-defined]
            reader, writer = await asyncio.open_connection(HOST, port, ssl=client)
            writer.write(b"GET /v1/time HTTP/1.1\r\nHost: box\r\n\r\n")
            assert await asyncio.wait_for(reader.readline(), 5) == b"HTTP/1.1 200 OK\r\n"
            writer.close()
    finally:
        await service.close()


@pytest.mark.parametrize(
    ("extra", "accepted"),
    [
        ([], True),
        (["--device-host", HOST, "--trust", "box.der"], True),
        (["--device-host", HOST], False),
        (["--cert", "a", "--key", "b"], False),
    ],
)
def test_startup_options(monkeypatch: pytest.MonkeyPatch, extra: list[str], accepted: bool) -> None:
    monkeypatch.setattr(sys, "argv", ["grizzlycloud", "--create-certificates", *extra])
    if accepted:
        assert cli.arguments().create_certificates
    else:
        with pytest.raises(SystemExit):
            cli.arguments()
