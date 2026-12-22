"""CC3200 boot, disconnections and content version transitions on real local sockets."""

import ssl
from io import BytesIO
from pathlib import Path

import httpx
import pytest
from grizzlycloud.service import Service, TagChange
from grizzlycloud.taf import build_header
from grizzlycloud.tls import listen, server_context
from test_device_upstream import RUID, TOKEN, _taf
from test_integration import HOST, _identity


def _headers(response: httpx.Response) -> int:
    lines = [
        f"HTTP/1.1 {response.status_code} {response.reason_phrase}",
        *(f"{key}: {value}" for key, value in response.headers.multi_items()),
        "",
        "",
    ]
    return len("\r\n".join(lines))


def _inventory(audio_id: int) -> bytes:
    return bytes.fromhex("0a0e09" + RUID + "15") + audio_id.to_bytes(4, "little")


async def test_multiple_boots_and_versions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import hashlib

    monkeypatch.delenv("GRIZZLYCLOUD_UPSTREAM_CONFIG", raising=False)
    cert, key = _identity(tmp_path, "server")
    device, device_key = _identity(tmp_path, "speaker")
    context = server_context(cert, key, device)
    client = ssl.create_default_context(cafile=str(cert))
    client.maximum_version = ssl.TLSVersion.TLSv1_2
    client.set_ciphers("ECDHE-RSA-AES128-SHA256")
    client.load_cert_chain(device, device_key)
    data = tmp_path / "data"
    path = "/v2/content/" + RUID
    inv = "/v1/freshness-check"
    claim = "/v1/claim/" + RUID
    original = _taf()
    payload = original[4096:-1] + b"Z"
    newer = (
        build_header(15, len(payload), hashlib.sha1(payload, usedforsecurity=False).digest())
        + payload
    )
    marker = bytes.fromhex("09" + RUID)
    for index in range(2):
        service = Service(data)
        await service.start()
        try:
            async with listen(service, context, HOST, 0) as listener:
                address = listener.sockets[0].getsockname()[1]  # type: ignore[attr-defined]

                def connection(port: int = address) -> httpx.AsyncClient:
                    return httpx.AsyncClient(
                        base_url=f"https://{HOST}:{port}",
                        headers={"Authorization": TOKEN},
                        verify=client,
                        trust_env=False,
                    )

                async with connection() as box:
                    responses = [await box.get("/v1/time")]
                    assert responses[0].content.isdigit()
                    for slot in (4, 5, 2, 6, 3):
                        version = await box.get(f"/v1/ota/{slot}?cv=1")
                        assert version.status_code == 304 and not version.content
                        responses.append(version)
                    assert (await box.get("/v1/content/0000000100000000")).status_code == 404
                    responses.append(await box.post(inv, content=_inventory(7)))
                    assert len(responses[-1].content) == 14
                    assert len({id(r.extensions["network_stream"]) for r in responses}) == 1
                    if index == 0:
                        assert (await box.get(path)).status_code == 404
                        item = await service.add_media(BytesIO(original), "Test A")
                        await service.assign(RUID, TagChange(media_id=item.id))
                    for _ in range(2):
                        full = await box.get(path)
                        assert full.status_code == 200 and full.content == original
                        responses.append(full)
                        receipt = await box.get(claim)
                        assert receipt.status_code == 204 and receipt.content == b""
                        responses.append(receipt)
                    assert max(map(_headers, responses)) <= 351
                async with connection() as resumed:
                    partial = await resumed.get(
                        path, headers={"Range": "bytes=512-", "If-Range": "7"}
                    )
                    assert partial.status_code == 206 and partial.content == original[512:]
                    assert _headers(partial) <= 351
                    assert (await resumed.post("/v1/log", content=b"992 (0)")).status_code == 200
                    if index == 1:
                        replacement = await service.add_media(BytesIO(newer), "Test B")
                        await service.assign(RUID, TagChange(media_id=replacement.id))
                        marked = await resumed.post(inv, content=_inventory(7))
                        assert marked.content.startswith(marker)
                        stale = await resumed.get(
                            path, headers={"Range": "bytes=512-", "If-Range": "7"}
                        )
                        assert stale.status_code == 200 and stale.content == newer
                        assert len((await resumed.post(inv, content=_inventory(15))).content) == 14
                        replacement.path.write_bytes(newer[:-1])
                        assert len((await resumed.post(inv, content=_inventory(7))).content) == 14
                        assert (await resumed.get(path)).status_code == 404
                        await service.assign(RUID, TagChange(media_id=None))
                        assert (await resumed.get(path)).status_code == 404
                state = await service.state()
                assert len(state.boxes) == len(state.tags) == 1
                assert not any(event.kind == "playback.started" for event in state.events)
        finally:
            await service.close()
