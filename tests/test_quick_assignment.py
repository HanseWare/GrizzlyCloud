"""Race two tag observations and check shared device-only listening marks."""

import asyncio
import hashlib
from pathlib import Path

from grizzlycloud.device import record_rtnl
from grizzlycloud.taf import build_header
from grizzlycloud.wire import BoxSettings, inventory_payload, marked_items
from test_box_profiles import client
from test_management import RUID, TAG, sample, setup, started

URL = "/api/quick-assignment"


async def test_new_tag_only_once(tmp_path: Path) -> None:
    async with started(tmp_path) as (service, admin):
        key = await setup(admin)
        one = await admin.put(URL + "/next", json={"media_id": key})
        assert one.status_code == 200 and one.json()["until"]
        assert (await admin.put(URL + "/next", json={"media_id": key})).status_code == 409
        await service.observe(RUID)
        await admin.put("/api/tags/0000000000000032", json={"name": "Manual"})
        assert (await admin.get(URL)).json()["next_media"] == key
        await asyncio.gather(
            service.observe("0000000000000001"), service.observe("0000000000000002")
        )
        assert not (await admin.get(URL)).json()["next_media"]
        tags = (await service.state()).tags
        assert sum(t.media_id == key for t in tags if t.ruid != RUID) == 1
        await admin.put(URL + "/next", json={"media_id": key})
        await admin.put(URL + "/next", json={"media_id": None})
        assert not (await admin.get(URL)).json()["until"]


async def test_flex_refresh_and_deletion(tmp_path: Path) -> None:
    async with started(tmp_path) as (service, admin):
        key = await setup(admin)
        assert (
            await admin.put(URL + "/flex", json={"ruid": RUID, "media_id": key})
        ).status_code == 200
    async with started(tmp_path) as (service, admin):
        assert (await admin.get(URL)).json()["flex"] == RUID
        async with client(service, "one", BoxSettings()) as speaker:
            data = inventory_payload({RUID: 2345})
            assert marked_items(
                (await speaker.post("/v1/freshness-check", content=data)).content
            ) == {RUID}
            await admin.put(URL + "/flex", json={"ruid": None})
            assert not marked_items(
                (await speaker.post("/v1/freshness-check", content=data)).content
            )
            assert (await service.state()).tags[0].media_id == key
        await admin.put(URL + "/flex", json={"ruid": RUID})
        await admin.delete(TAG)
        assert not (await admin.get(URL)).json()["flex"]


VALID = bytes.fromhex("12 1c 09 0100000000000000 10 01 18 00 20 0f 28 b343 32 08 8a03020101badcfe")
START = bytes.fromhex("1a 07 0d 01000000 10 0c")
STOP = bytes.fromhex("1a 07 0d 01000000 10 0d")
AUDIO = bytes.fromhex("12 18 09 0100000000000000 10 01 18 00 20 14 28 9335 32 04")
MATCH = AUDIO + (2345).to_bytes(4, "little")
FLAGS = "/api/progress/device"


async def test_listening_marks_require_playback_and_matching_id(tmp_path: Path) -> None:
    async with started(tmp_path) as (service, admin):
        key = await setup(admin)
        async with client(service, "one", BoxSettings()) as speaker:
            headers = {"Authorization": "BD " + "0" * 64}
            url = "/v2/content/" + RUID
            assert (await speaker.get(url, headers=headers)).status_code == 200
            assert (await admin.get("/api/progress/device")).json() == {}
            for frame in (VALID, MATCH, START, STOP):
                await record_rtnl(service, "one", frame)
            assert (await admin.get(FLAGS)).json() == {}
            await admin.put("/api/settings", json={"values": {"mark_device_listened": True}})
            assert (
                await speaker.get(url, headers=headers | {"Range": "bytes=0-49"})
            ).status_code == 206
            assert (await admin.get("/api/progress/device")).json() == {}
            assert (await speaker.get(url, headers=headers)).status_code == 200
            assert (await admin.get(FLAGS)).json() == {}
            await record_rtnl(service, "one", START)
            assert (await admin.get(FLAGS)).json() == {}
            await record_rtnl(service, "one", MATCH)
            assert key in (await admin.get(FLAGS)).json()
            assert (await admin.get("/api/progress")).json() == {}
            result = await admin.put(
                "/api/media/" + key + "/device-listened", json={"listened": False}
            )
            assert result.status_code == 204
            assert (await admin.get(FLAGS)).json() == {}
            for frame in (STOP, VALID, MATCH):
                await record_rtnl(service, "one", frame)
            assert (await admin.get(FLAGS)).json() == {}
            await record_rtnl(service, "one", START)
            assert key in (await admin.get(FLAGS)).json()


async def test_no_mark_for_unrelated_or_stale_reports(tmp_path: Path) -> None:
    async with started(tmp_path) as (service, admin):
        await setup(admin)
        await admin.put("/api/settings", json={"values": {"mark_device_listened": True}})
        for box in ("one", "two"):
            await record_rtnl(service, box, VALID)
        await record_rtnl(service, "one", MATCH)
        await record_rtnl(service, "two", START)
        assert (await admin.get(FLAGS)).json() == {}
        wrong = AUDIO + (9876).to_bytes(4, "little")
        for sequence in (
            (VALID, START, wrong),
            (VALID, MATCH, STOP, START),
            (VALID, MATCH, VALID, START),
        ):
            for frame in sequence:
                await record_rtnl(service, "one", frame)
            assert (await admin.get(FLAGS)).json() == {}
        await record_rtnl(service, "one", VALID)
        await record_rtnl(service, "one", MATCH)
        await admin.put("/api/settings", json={"values": {"mark_device_listened": False}})
        await admin.put("/api/settings", json={"values": {"mark_device_listened": True}})
        await record_rtnl(service, "one", START)
        assert (await admin.get(FLAGS)).json() == {}
        pending = service.playback_marks._pending["one"]
        service.playback_marks._pending["one"] = pending.model_copy(
            update={"at": "2020-01-01T00:00:00+00:00"}
        )
        await record_rtnl(service, "one", MATCH)
        assert (await admin.get(FLAGS)).json() == {}


async def test_same_id_reassignment_cannot_identify_cached_title(tmp_path: Path) -> None:
    async with started(tmp_path) as (service, admin):
        key = await setup(admin)
        data = sample()[4096:].replace(b"sound", b"other")
        second = (
            build_header(2345, len(data), hashlib.sha1(data, usedforsecurity=False).digest()) + data
        )
        result = await admin.post("/api/media", files={"file": ("other.taf", second)})
        assert result.status_code == 201
        replacement = result.json()["id"]
        assert replacement != key and result.json()["audio_id"] == 2345
        await admin.put("/api/settings", json={"values": {"mark_device_listened": True}})
        await record_rtnl(service, "one", VALID)
        await record_rtnl(service, "one", MATCH)
        assert (await admin.put(TAG, json={"media_id": replacement})).status_code == 200
        await record_rtnl(service, "one", START)
        assert (await admin.get(FLAGS)).json() == {}
        for frame in (VALID, MATCH, START):
            await record_rtnl(service, "one", frame)
        assert (await admin.get(FLAGS)).json() == {}
        assert (
            await admin.put(
                "/api/media/" + replacement + "/device-listened", json={"listened": True}
            )
        ).status_code == 204
        assert list((await admin.get(FLAGS)).json()) == [replacement]
