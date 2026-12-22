"""Wire examples use synthetic high-bit identifiers and inert local media."""

import hashlib
from collections.abc import AsyncIterator
from io import BytesIO
from pathlib import Path

import pytest
from grizzlycloud.device import create_device_app, record_rtnl
from grizzlycloud.service import Service, TagChange
from grizzlycloud.taf import build_header
from grizzlycloud.wire import BoxSettings, Event, decode_rtnl, freshness
from httpx import ASGITransport, AsyncClient
from starlette.types import Receive, Scope, Send

RUID = "563412abefbeadde"
V2 = "/v2/content/" + RUID
AUTH = {"Authorization": "BD " + "0" * 64}
SETTINGS = bytes.fromhex("10 07 18 00 20 01 28 00 30 01 38 00 40 00")
VALID = bytes.fromhex("12 1c 09 0100000000000000 10 01 18 00 20 0f 28 b343 32 08 ab123456deadbeef")
STARTED = bytes.fromhex("1a 07 0d 01000000 10 0c")


def _entry(ruid: str, audio_id: int) -> bytes:
    return bytes.fromhex("0a 0e 09" + ruid + "15") + audio_id.to_bytes(4, "little")


def test_freshness_ignores_unknown_and_current_and_deduplicates() -> None:
    entries = _entry(RUID, 11) * 2 + _entry("1234567890abcdef", 17)
    assert freshness(entries, {}, BoxSettings()) == (SETTINGS, 0)
    assert freshness(entries, {RUID: 11}, BoxSettings()) == (SETTINGS, 0)
    expected = bytes.fromhex("09" + RUID) + SETTINGS
    assert freshness(entries, {RUID: 8}, BoxSettings()) == (expected, 1)


def test_freshness_bounds_and_custom_settings() -> None:
    keys = [f"{i:016x}" for i in range(80)]
    config = BoxSettings(speaker=1, headphones=2, skip=False, reverse=True, led=2)
    raw = b"".join(_entry(key, 0) for key in keys)
    answer, count = freshness(raw, dict.fromkeys(keys, 1), config)
    assert count == 32
    assert len(answer) == 302
    assert answer.endswith(bytes.fromhex("10 07 18 01 20 00 28 01 30 01 38 02 40 02"))
    with pytest.raises(ValueError):
        BoxSettings(speaker=4)


def test_rtnl_word_order_and_partial_frames() -> None:
    assert decode_rtnl(VALID) == [Event("tag.valid", ruid=RUID)]
    assert decode_rtnl(STARTED) == [Event("playback.started")]
    assert decode_rtnl(STARTED[:-1] + bytes([13])) == [Event("playback.stopped")]
    assert decode_rtnl(STARTED[:-1] + bytes([127])) == []
    with pytest.raises(ValueError):
        decode_rtnl(VALID[:-1])
    with pytest.raises(ValueError):
        decode_rtnl(bytes.fromhex("12 00"))


@pytest.fixture
async def service(tmp_path: Path) -> AsyncIterator[Service]:
    service = Service(tmp_path)
    await service.start()
    try:
        yield service
    finally:
        await service.close()


@pytest.fixture
async def client(service: Service) -> AsyncIterator[AsyncClient]:
    app = create_device_app(service)

    async def authenticated(scope: Scope, receive: Receive, send: Send) -> None:
        scope["state"] = {"box_id": "test"}
        await app(scope, receive, send)

    transport = ASGITransport(app=authenticated)
    async with AsyncClient(transport=transport, base_url="https://test") as client:
        yield client


async def test_boot_and_device_isolation(client: AsyncClient) -> None:
    assert (await client.get("/v1/time")).content.isdigit()
    for slot in (4, 5, 2, 6, 3):
        assert (await client.get(f"/v1/ota/{slot}?cv=1")).status_code == 304
    assert (await client.post("/v1/log", content=b"ignored")).status_code == 200
    assert (await client.post("/v1/freshness-check", content=b"")).content == SETTINGS
    assert (await client.post("/v1/freshness-check", content=b"invalid")).status_code == 400
    assert (await client.post("/v1/log", content=bytes(130 * 1024))).status_code == 413
    for path in ("/api/state", "/openapi.json", "/docs", "/v1/content/0000000100000000"):
        assert (await client.get(path)).status_code == 404


async def test_tag_discovered_once_across_transports(service: Service, client: AsyncClient) -> None:
    assert (await client.get(V2)).status_code == 401
    assert (await client.get(V2 + "a", headers=AUTH)).status_code == 404
    assert (await client.get(V2, headers=AUTH)).status_code == 404
    await record_rtnl(service, "test", VALID)
    await record_rtnl(service, "test", STARTED)
    assert (await client.get("/v1/claim/" + RUID.upper(), headers=AUTH)).status_code == 204
    state = await service.state()
    assert [tag.uid for tag in state.tags] == ["DEADBEEFAB123456"]
    assert [box.id for box in state.boxes] == ["test"]
    assert {e.kind for e in state.events} >= {"tag.valid", "playback.started", "tag.claimed"}


async def test_download_and_resume(service: Service, client: AsyncClient) -> None:
    def page(data: bytes) -> bytes:
        return b"OggS" + bytes(22) + bytes([1, len(data)]) + data

    payload = page(b"OpusHead") + page(b"OpusTags") + page(b"sample")
    digest = hashlib.sha1(payload, usedforsecurity=False).digest()
    taf = build_header(42, len(payload), digest) + payload
    media = await service.add_media(BytesIO(taf), "Test")
    await service.assign(RUID, TagChange(media_id=media.id))
    reply = await client.post("/v1/freshness-check", content=_entry(RUID, 1))
    assert reply.content == bytes.fromhex("09" + RUID) + SETTINGS
    full = await client.get(V2, headers=AUTH)
    assert full.content == taf
    assert full.headers["content-type"] == "application/octet-stream"
    assert (await client.get("/v1/content/" + RUID)).content == taf
    partial = await client.get(V2, headers={**AUTH, "Range": "bytes=4096-", "If-Range": "42"})
    assert partial.status_code == 206
    assert partial.content == payload
    event = (await service.state()).events[0]
    assert event.kind == "content.response" and event.detail == f"HTTP 206 · {len(payload)} B"
    assert partial.headers["content-range"] == f"bytes 4096-{len(taf) - 1}/{len(taf)}"
    restart = await client.get(V2, headers={**AUTH, "Range": "bytes=512-", "If-Range": "41"})
    assert restart.status_code == 200
    assert restart.content == taf
    assert (await client.get(V2, headers={**AUTH, "Range": "bytes=1-3"})).content == taf[1:4]
    assert (await client.get(V2, headers={**AUTH, "Range": "bytes=99999-"})).status_code == 416


def test_telemetry_filters_short_and_unknown_traces() -> None:
    prefix = bytes.fromhex("09 0100000000000000 10 01 18 00")

    def rpc(group: int, code: int, data: bytes) -> bytes:
        # All examples use two-byte unsigned varints for the event code.
        trace = prefix + bytes([32, group, 40, (code & 127) | 128, code >> 7, 50, len(data)]) + data
        return bytes([18, len(trace)]) + trace

    assert decode_rtnl(rpc(15, 8627, bytes(7))) == []
    assert decode_rtnl(rpc(15, 8630, VALID[-8:])) == [Event("tag.removed", ruid=RUID)]
    assert decode_rtnl(rpc(15, 8646, VALID[-8:])) == [Event("tag.invalid", ruid=RUID)]
    assert decode_rtnl(rpc(6, 785, b"private")) == []
    assert decode_rtnl(rpc(20, 6803, bytes.fromhex("01000080"))) == [
        Event("playback.audio_id", detail="2147483649")
    ]
    assert decode_rtnl(rpc(27, 8672, bytes(8) + bytes.fromhex("05000000"))) == [
        Event("volume.changed", detail="5")
    ]
