"""Only loopback peers and ephemeral credentials are used by these tests."""

import asyncio
import hashlib
import ssl
from pathlib import Path

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from grizzlycloud.api import create_app
from grizzlycloud.device import create_device_app
from grizzlycloud.service import Service
from grizzlycloud.taf import build_header
from grizzlycloud.tls import listen, server_context
from test_integration import HOST, _identity

RUID = "1234567890abcdef"
TOKEN = "BD " + "f0" * 32
PATH = "/v2/content/" + RUID


def _taf() -> bytes:
    def page(data: bytes) -> bytes:
        return b"OggS" + bytes(22) + bytes([1, len(data)]) + data

    payload = page(b"OpusHead") + page(b"OpusTags") + page(b"sample")
    return (
        build_header(7, len(payload), hashlib.sha1(payload, usedforsecurity=False).digest())
        + payload
    )


def test_reject_unsafe_routes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    service = Service(tmp_path)
    config = tmp_path / "policy.toml"
    monkeypatch.setenv("GRIZZLYCLOUD_UPSTREAM_CONFIG", str(config))
    for origin in (
        "http://example.test",
        "https://name:secret@example.test",
        "https://example.test/other",
    ):
        config.write_text(f"""[[route]]
box = "Box-000000000000"
origin = "{origin}"
cert = "speaker.pem"
key = "speaker.key"
trust = "trust.pem"
ruids = ["{RUID}"]
""")
        with pytest.raises(ValueError):
            create_device_app(service)


async def test_mtls_download_is_bound_to_speaker_and_route(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server_cert, server_key = _identity(tmp_path, "server")
    device, device_key = _identity(tmp_path, "device")
    second, second_key = _identity(tmp_path, "other")
    remote_cert, remote_key = _identity(tmp_path, "upstream")
    trust = tmp_path / "clients.pem"
    trust.write_bytes(device.read_bytes() + second.read_bytes())
    context = server_context(server_cert, server_key, trust)
    remote_context = server_context(remote_cert, remote_key, device)
    identity = (
        x509.load_pem_x509_certificate(device.read_bytes()).fingerprint(hashes.SHA256()).hex()
    )
    config = tmp_path / "policy.toml"
    content = _taf()
    service = Service(tmp_path / "data")
    await service.start()
    received = []
    reports: list[bytes] = []
    current = bytes.fromhex("0a0e09" + RUID + "1507000000")
    unrelated = bytes.fromhex("0a0e09" + "00" * 8 + "1501000000")

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            head = await reader.readuntil(b"\r\n\r\n")
            if head.startswith(b"POST /v1/freshness-check "):
                assert TOKEN.encode() not in head
                reports.append(await reader.readexactly(len(current)))
                # One allowed mark, an unrelated one, and unwanted louder volume settings.
                response = bytes.fromhex(
                    "09" + RUID + "09" + "00" * 8 + "1007180320012800300138034000"
                )
                writer.write(
                    f"HTTP/1.1 200 OK\r\nContent-Length: {len(response)}\r\n\r\n".encode()
                    + response
                )
                await writer.drain()
                return
            received.append(head)
            if len(received) == 1:
                reply = b"302 Found\r\nLocation: /should-never-follow\r\nContent-Length: 0\r\n\r\n"
            else:
                body = b"incomplete" if len(received) == 2 else content
                reply = f"200 OK\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body
            writer.write(b"HTTP/1.1 " + reply)
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    def peer(public: Path, private: Path) -> ssl.SSLContext:
        tls = ssl.create_default_context(cafile=str(server_cert))
        tls.load_cert_chain(public, private)
        return tls

    remote = await asyncio.start_server(serve, HOST, 0, ssl=remote_context)
    try:
        async with remote:
            port = remote.sockets[0].getsockname()[1]
            config.write_text(f"""[[route]]
box = "Box-{identity[:12]}"
origin = "https://{HOST}:{port}"
cert = "device.pem"
key = "device.key"
trust = "upstream.pem"
ruids = ["{RUID}"]
check_updates = true
""")
            monkeypatch.setenv("GRIZZLYCLOUD_UPSTREAM_CONFIG", str(config))
            async with listen(service, context, HOST, 0) as listener:
                address = listener.sockets[0].getsockname()[1]  # type: ignore[attr-defined]
                url = f"https://{HOST}:{address}"
                auth = {"Authorization": TOKEN}
                async with httpx.AsyncClient(
                    verify=peer(device, device_key), trust_env=False, base_url=url, headers=auth
                ) as box:
                    assert service.boxes.diagnostics.cloud_enabled
                    assert (await box.get("/v2/content/" + "0" * 16)).status_code == 404
                    assert (await box.get("/v1/content/" + RUID)).status_code == 404
                    assert (await box.get("/v1/claim/" + RUID)).status_code == 204
                    assert not received
                    assert (await box.get(PATH)).status_code == 502
                    assert len(received) == 1
                    assert (await box.get(PATH)).status_code == 502
                    cache = service.data_dir / "upstream-cache"
                    assert not list(cache.iterdir())
                    first = await box.get(PATH, headers={"X-Private": "ignore"})
                    assert first.status_code == 200 and first.content == content
                    assert len(received) == 3
                    assert received[-1].startswith(f"GET {PATH} HTTP/1.1".encode())
                    assert TOKEN.encode() in received[-1] and b"X-Private" not in received[-1]
                    (entry,) = list(cache.iterdir())
                    assert entry.read_bytes() == content
                    inventory = current + unrelated
                    assert (
                        await box.post("/v1/freshness-check", content=inventory)
                    ).content == bytes.fromhex("09" + RUID + "1007180020012800300138004000")
                    assert reports == [current]
                    remote.close()
                    await remote.wait_closed()
                    local = await box.post("/v1/freshness-check", content=inventory)
                    assert local.content == bytes.fromhex("1007180020012800300138004000")
                    second_read = await box.get(
                        PATH, headers={"Range": "bytes=4096-", "If-Range": "7"}
                    )
                    assert second_read.status_code == 206 and second_read.content == content[4096:]
                    assert len(received) == 3
                async with httpx.AsyncClient(
                    verify=peer(second, second_key), trust_env=False, base_url=url, headers=auth
                ) as other:
                    assert (await other.get(PATH)).status_code == 404
                api = httpx.ASGITransport(app=create_app(service))
                async with httpx.AsyncClient(transport=api, base_url="http://test") as admin:
                    inventory_json = (await admin.get("/api/cache")).json()
                    assert inventory_json["entries"] == 1 and inventory_json["size"] == len(content)
                    cached = inventory_json["items"][0]
                    assert cached["ruid"] == RUID and cached["box"] == "Box-" + identity[:12]
                    assert not cached["expired"]
                    assert (await admin.delete("/api/cache?riud=invalid")).status_code == 422
                    assert (await admin.delete("/api/cache?ruid=bad")).status_code == 422
                    assert (await admin.delete("/api/cache?ruid=" + "0" * 16)).json()[
                        "entries"
                    ] == 1
                    assert (await admin.delete("/api/cache?ruid=" + RUID.upper())).json()[
                        "entries"
                    ] == 0
                    assert not entry.exists()
                state = await service.state()
                assert not state.media and not state.tags[0].media_id
                assert TOKEN not in state.model_dump_json()
                assert TOKEN.encode() not in (service.data_dir / "library.sqlite3").read_bytes()
    finally:
        await service.close()


async def test_duplicate_and_malformed_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GRIZZLYCLOUD_UPSTREAM_CONFIG", raising=False)
    service = Service(tmp_path)
    await service.start()
    try:
        from starlette.types import Receive, Scope, Send

        app = create_device_app(service)

        async def caller(scope: Scope, receive: Receive, send: Send) -> None:
            scope["state"] = {"box_id": "test"}
            await app(scope, receive, send)

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=caller), base_url="https://test"
        ) as box:
            for path in (PATH, "/v1/claim/" + RUID):
                for value in (TOKEN[:-1], TOKEN.lower(), "Bearer test", "BD " + "Z" * 64):
                    assert (
                        await box.get(path, headers={"Authorization": value})
                    ).status_code == 401
                duplicate = [("Authorization", TOKEN), ("Authorization", TOKEN)]
                assert (await box.get(path, headers=duplicate)).status_code == 401
            assert not (await service.state()).tags
    finally:
        await service.close()


async def test_cache_deletion_is_confined(tmp_path: Path) -> None:
    service = Service(tmp_path)
    await service.start()
    try:
        private = tmp_path / "upstream-cache"
        private.mkdir()
        name = "b" * 64 + ".taf"
        local = tmp_path / "media" / name
        local.write_bytes(_taf())
        (private / name).write_bytes(local.read_bytes())
        retained = [private / "test.taf", private / "test.part", private / "metadata.json"]
        for path in retained:
            path.write_bytes(b"untouched")
        api = httpx.ASGITransport(app=create_app(service))
        async with httpx.AsyncClient(transport=api, base_url="http://test") as admin:
            items = (await admin.get("/api/cache")).json()
            assert items["entries"] == 1 and items["items"][0]["ruid"] is None
            assert (await admin.delete("/api/cache?ruid=" + RUID)).json()["entries"] == 1
            assert (await admin.delete("/api/cache")).json()["entries"] == 0
            assert (await admin.delete("/api/cache")).json()["entries"] == 0
        assert local.read_bytes() == _taf()
        assert all(path.read_bytes() == b"untouched" for path in retained)
    finally:
        await service.close()
