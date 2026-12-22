"""Exercise upload, snapshots, event publication and playback without real device data."""

import asyncio
import hashlib
import json
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from grizzlycloud.api import create_app
from grizzlycloud.service import Service
from grizzlycloud.taf import BLOCK, build_header
from grizzlycloud.uid import UID
from httpx import ASGITransport, AsyncClient
from starlette.types import Message

RUID = "cdab018044332211"


def test_unsigned_uid_boundaries() -> None:
    for number in (0, 1, 2**31 - 1, 2**31, 2**32, 2**53 + 1, 2**63, 2**64 - 1):
        tag = UID.from_int(number)
        assert len(tag.uid) == len(tag.ruid) == 16
        assert UID.from_uid(tag.uid.lower()) == UID.from_ruid(tag.ruid.upper()) == tag
    for invalid in (-1, 2**64, True):
        with pytest.raises(ValueError):
            UID.from_int(invalid)
    with pytest.raises(ValueError):
        UID.from_rtnl(bytes(7))
    with pytest.raises(ValueError):
        UID.from_ruid("12 3456789012345")


def test_rtnl_low_word_sign_extension() -> None:
    # Bit 31 is set in both synthetic tags. The first 32 bits of the UID must survive.
    for low, ruid in [("8001ABCD", RUID), ("FFFFFFFF", "ffffffff44332211")]:
        tag = UID.from_rtnl(bytes.fromhex(low + "11223344"))
        assert tag.uid == "11223344" + low
        assert tag.ruid == ruid


def _page(size: int, prefix: bytes) -> bytes:
    # Synthetic lacing tables test framing; no production headers or audio payloads.
    entries = (size - 27 + 255) // 256
    packet_size = size - 27 - entries
    lacing = bytes([255] * (entries - 1) + [packet_size % 255])
    return b"OggS" + bytes(22) + bytes([entries]) + lacing + prefix.ljust(packet_size, b"\0")


def _file(audio: bytes) -> bytes:
    digest = hashlib.sha1(audio, usedforsecurity=False).digest()
    return build_header(0xE0001234, len(audio), digest) + audio


@pytest.fixture
def taf() -> bytes:
    # Multiple pages share the first block; a short final page has no EOS flag.
    return _file(
        _page(47, b"OpusHead")
        + _page(465, b"OpusTags")
        + _page(3584, b"first")
        + _page(4096, b"second")
        + _page(36, b"last")
    )


@pytest.fixture
async def library(tmp_path: Path) -> AsyncIterator[Service]:
    service = Service(tmp_path)
    await service.start()
    try:
        yield service
    finally:
        await service.close()


@pytest.fixture
async def api(library: Service) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(
        transport=ASGITransport(app=create_app(library)), base_url="http://localhost"
    ) as client:
        yield client


async def test_upload_and_preview(api: AsyncClient, library: Service, taf: bytes) -> None:
    async with library.subscribe() as inbox:
        response = await api.post("/api/media", files={"file": ("sample.taf", taf)})
        assert response.status_code == 201
        assert (await asyncio.wait_for(inbox.get(), timeout=1)).kind == "media.added"
    media = response.json()
    assert media["audio_id"] == 0xE0001234
    assert "path" not in media
    assert media["title"] == "sample" and media["chapters"] == 1
    assert media["size"] == len(taf)
    repeated = await api.post("/api/media", files={"file": ("second.taf", taf)})
    assert repeated.json() == media
    assert (await api.get("/api/state")).json()["media"] == [media]

    url = f"/api/media/{media['id']}/audio"
    payload = taf[BLOCK:]
    assert (await api.get(url)).content == payload
    head = await api.head(url)
    assert head.headers["content-length"] == str(len(payload))
    assert head.content == b""
    for region, expected in [
        ("0-3", b"OggS"),
        ("77-", payload[77:]),
        ("-5", payload[-5:]),
        ("4093-4099", payload[4093:4100]),
    ]:
        part = await api.get(url, headers={"Range": f"bytes={region}"})
        assert part.status_code == 206
        assert part.content == expected
        assert part.headers["content-range"].endswith(f"/{len(payload)}")
    assert (await api.get(url, headers={"Range": "bytes=9000-"})).status_code == 416


async def test_assign_discover_and_persist(api: AsyncClient, library: Service, taf: bytes) -> None:
    media = (await api.post("/api/media", files={"file": ("sample.taf", taf)})).json()
    assert (await api.put("/api/tags/INVALID", json={})).status_code == 422
    url = f"/api/tags/{RUID.upper()}"
    assert (await api.put(url, json={"media_id": "0" * 64})).status_code == 404
    assert not (await library.state()).tags

    await asyncio.gather(*(library.observe(RUID) for _ in range(8)))
    assert len((await library.state()).tags) == 1
    assigned = await api.put(url, json={"media_id": media["id"]})
    assert assigned.status_code == 200
    assert assigned.json()["uid"] == "112233448001ABCD"
    assert assigned.json()["ruid"] == RUID
    assert (await api.put(url, json={"name": "Story"})).json()["media_id"] == media["id"]
    await library.record("tag.valid", ruid=RUID.upper(), box="test-box")
    await library.close()
    await library.start()
    item = await library.resolve(RUID)
    assert item is not None and item.path.read_bytes() == taf
    assert await library.audio_ids() == {RUID: media["audio_id"]}
    snapshot = (await api.get("/api/state")).json()
    assert snapshot["boxes"][0]["online"]
    assert snapshot["events"][0]["ruid"] == RUID
    assert snapshot["tags"][0]["name"] == "Story"
    assert (await api.put(url, json={"media_id": None})).json()["media_id"] is None
    assert await library.resolve(RUID) is None


async def test_reject_invalid_media(api: AsyncClient, taf: bytes, tmp_path: Path) -> None:
    for invalid in [
        b"bad",
        taf[:-1],
        taf + b"\0",
        taf[:-1] + b"!",
        _file(b"bogus"),
        _file(_page(4097, b"OpusHead")),
    ]:
        response = await api.post("/api/media", files={"file": ("audio.taf", invalid)})
        assert response.status_code == 422
    assert not list((tmp_path / "media").iterdir())
    assert (await api.get("/api/state")).json()["media"] == []


async def test_sse_delivers_committed_events(library: Service) -> None:
    # Drive the streaming ASGI endpoint directly. HTTPX buffers an infinite stream.
    outgoing: asyncio.Queue[Message] = asyncio.Queue()
    incoming: asyncio.Queue[Message] = asyncio.Queue()
    await incoming.put({"type": "http.request", "body": b""})
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/api/events",
        "query_string": b"",
        "headers": [],
    }
    app = create_app(library)
    task = asyncio.create_task(app(scope, incoming.get, outgoing.put))
    try:
        async with asyncio.timeout(3):
            assert (await outgoing.get())["status"] == 200
            assert b'"ready"' in (await outgoing.get())["body"]
            await library.record("tag.valid", ruid=RUID, box="synthetic")
            frame = (await outgoing.get())["body"].decode()
            event = json.loads(frame.split("data: ")[1])
            assert event == (await library.state()).events[0].model_dump()
            assert frame.splitlines()[0] == f"id: {event['id']}"
    finally:
        await incoming.put({"type": "http.disconnect"})
        await asyncio.wait_for(task, timeout=3)


async def test_missing_and_truncated_media(api: AsyncClient, library: Service, taf: bytes) -> None:
    media = (await api.post("/api/media", files={"file": ("sample.taf", taf)})).json()
    await api.put(f"/api/tags/{RUID}", json={"media_id": media["id"]})
    item = await library.resolve(RUID)
    assert item is not None
    item.path.write_bytes(taf[:BLOCK])
    assert await library.audio_ids() == {}
    assert await library.resolve(RUID) is None
    item.path.unlink()
    assert await library.audio_ids() == {}
    assert (await api.get(f"/api/media/{media['id']}/audio")).status_code == 404
    await api.post("/api/media", files={"file": ("sample.taf", taf)})
    assert await library.audio_ids() == {RUID: media["audio_id"]}


async def test_cross_site_write(api: AsyncClient, taf: bytes) -> None:
    response = await api.post(
        "/api/media", files={"file": ("sample.taf", taf)}, headers={"Sec-Fetch-Site": "cross-site"}
    )
    assert response.status_code == 403


async def test_index_keeps_every_sibling(api: AsyncClient) -> None:
    siblings = {RUID, RUID[:8] + "ffffffff", RUID[:8] + "12345678"}
    for index, key in enumerate(sorted(siblings)):
        result = await api.put("/api/tags/" + key, json={"name": f"Sibling {index}"})
        assert result.status_code == 200
    tags = (await api.get("/api/state")).json()["tags"]
    assert {t["ruid"] for t in tags} == siblings
    assert len({t["name"] for t in tags}) == 3
