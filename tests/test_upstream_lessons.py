"""Problems known from TeddyCloud, reproduced against the local applications."""

import json
import random
from pathlib import Path
from typing import Any

import httpx
import pytest
from grizzlycloud import mqtt_speakers, random_title
from grizzlycloud.boxes import ProfileChange
from grizzlycloud.mqtt_client import Broker, Publisher
from grizzlycloud.service import Service, TagChange
from grizzlycloud.wire import inventory_payload, marked_items
from test_management import RUID, TAG, photo, sample, started
from test_mixed_tags import AUTH, FIRST, speaker

CONTENT = "/v2/content/" + RUID
SYNC = "/v1/freshness-check"
BOX = "Box-" + FIRST[:12]


def variant(audio_id: int, sound: bytes) -> bytes:
    """A valid file with a chosen audio ID and a recognizable end."""
    import hashlib

    from grizzlycloud.taf import build_header

    def page(body: bytes) -> bytes:
        return b"OggS" + bytes(22) + bytes([1, len(body)]) + body

    audio = page(b"OpusHead" + bytes(11)) + page(b"OpusTags") + page(sound)
    digest = hashlib.sha1(audio, usedforsecurity=False).digest()
    return build_header(audio_id, len(audio), digest) + audio


async def add(admin: httpx.AsyncClient, data: bytes, name: str = "one.taf") -> str:
    response = await admin.post("/api/media", files={"file": (name, data)})
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


async def marks(box: httpx.AsyncClient, audio_id: int) -> set[str]:
    reply = await box.post(SYNC, content=inventory_payload({RUID: audio_id}))
    assert reply.status_code == 200
    return marked_items(reply.content)


async def test_replacement_with_the_same_audio_id_is_downloaded_once(tmp_path: Path) -> None:
    async with started(tmp_path) as (service, admin), speaker(service) as box:
        old = await add(admin, sample())
        new = await add(admin, variant(2345, b"other"))
        third = await add(admin, variant(99, b"third"))
        await service.assign(RUID, TagChange(media_id=old))
        assert (await box.get(CONTENT)).content == sample()
        assert not await marks(box, 2345)
        # An upgrade replaces the previous trigger in an existing database.
        await service.boxes.start(service)
        await service.assign(RUID, TagChange(media_id=new))
        assert await marks(box, 2345) == {RUID}
        assert (await box.get(CONTENT)).content.endswith(b"other")
        assert not await marks(box, 2345)
        # A different audio ID is sufficient and needs no extra request.
        await service.assign(RUID, TagChange(media_id=third))
        rows = (await admin.get(TAG + "/redownloads")).json()
        assert [row["pending"] for row in rows] == [False]
        assert await marks(box, 2345) == {RUID}


async def playlist(service: Service, admin: httpx.AsyncClient, monkeypatch: Any) -> list[str]:
    """Three titles behind one compilation, without running the encoder."""
    keys = [await add(admin, variant(n, b"title %d" % n)) for n in (11, 12, 13)]
    whole = await add(admin, sample())
    titles = [await service.media(key) for key in keys]

    async def available(_: Service, media: Any) -> list[Any]:
        assert media.id == whole
        return [item for item in titles if item and item.path.is_file()]

    monkeypatch.setattr(random_title, "_titles", available)
    await service.assign(RUID, TagChange(media_id=whole, shuffle=True))
    return keys


async def test_random_title_changes_but_resumes_the_same_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with started(tmp_path) as (service, admin), speaker(service) as box:
        await playlist(service, admin, monkeypatch)
        files = {n: variant(n, b"title %d" % n) for n in (11, 12, 13)}
        heard: list[int] = []
        for _ in range(12):
            reply = await box.get(CONTENT)
            assert reply.status_code == 200
            (audio,) = [n for n, data in files.items() if data == reply.content]
            assert not heard or heard[-1] != audio
            heard.append(audio)
            # A resumed transfer never mixes two titles.
            region = {"Range": "bytes=4100-", "If-Range": str(audio)}
            rest = await box.get(CONTENT, headers=region)
            assert rest.status_code == 206 and rest.content == files[audio][4100:]
        assert set(heard) == {11, 12, 13}
        assert await marks(box, heard[-1]) == {RUID}
        service.picks.clear()  # restart
        rest = await box.get(CONTENT, headers={"Range": "bytes=4100-", "If-Range": "12"})
        assert rest.status_code == 206 and rest.content == files[12][4100:]
        for headers in (
            {"Range": "bytes=4100-", "If-Range": "777"},
            {"Range": "bytes=0-"},
        ):
            fresh = await box.get(CONTENT, headers=headers)
            assert fresh.status_code == 200 and fresh.content in files.values()
        service.picks.clear()
        fresh = await box.get(CONTENT, headers={"Range": "bytes=4100-"})
        assert fresh.status_code == 200 and fresh.content in files.values()


async def test_random_without_enough_titles_plays_the_assignment(tmp_path: Path) -> None:
    async with started(tmp_path) as (service, admin), speaker(service) as box:
        await service.assign(RUID, TagChange(media_id=await add(admin, sample()), shuffle=True))
        assert (await box.get(CONTENT)).content == sample()
        region = {"Range": "bytes=4100-", "If-Range": "2345"}
        assert (await box.get(CONTENT, headers=region)).content == sample()[4100:]
        backup = (await admin.get("/api/backup")).content
    async with started(tmp_path / "copy") as (service, admin):
        files = {"file": ("backup.zip", backup)}
        assert (await admin.post("/api/restore?preview=false", files=files)).status_code == 200
        (tag,) = (await service.state()).tags
        assert tag.shuffle and not tag.live


async def test_resume_with_the_audio_id_of_another_file(tmp_path: Path) -> None:
    """TeddyCloud #612: the rest of a new file must not complete an old one."""
    async with started(tmp_path) as (service, admin), speaker(service) as box:
        await service.assign(RUID, TagChange(media_id=await add(admin, sample())))
        for value, status in (("2345", 206), ("2344", 200)):
            reply = await box.get(CONTENT, headers={"Range": "bytes=4096-", "If-Range": value})
            assert reply.status_code == status
            assert reply.content == (sample()[4096:] if status == 206 else sample())


async def test_malformed_requests_never_fail_the_server(tmp_path: Path) -> None:
    """TeddyCloud #626: ASGI exceptions would propagate through this transport."""
    noise = random.Random(626)
    bodies = [b"", b"\x00", b"\xff" * 40, b"[]", b"null", b'{"items": 5}', b'{"items": [1, null]}']
    bodies += [b"[" * 5000, b'{"a":' * 5000, noise.randbytes(300)]
    async with started(tmp_path) as (service, _), speaker(service) as box:
        for body in bodies + [noise.randbytes(noise.randrange(1, 60)) for _ in range(60)]:
            for path in (SYNC, "/v3/freshness-check", "/v3/check-ota", "/v3/setup-status"):
                assert (await box.post(path, content=body)).status_code < 500
        for path in (
            "/v1/ota/",
            "/v1/ota/3",
            "/v1/ota/%C2%B2?cv=1",
            "/v1/ota/3?cv=x",
            "/v1/claim/",
        ):
            assert (await box.get(path)).status_code < 500
        for token in ("BD", "BD ", "BD " + "f" * 63, "BD " + "g" * 64, "Basic x"):
            reply = await box.get(CONTENT, headers={"Authorization": token})
            assert reply.status_code == 401
        for region in ("bytes=", "bytes=9-1", "bytes=-0", "bytes=99999999999999999999-", "x"):
            reply = await box.get(CONTENT, headers={**AUTH, "Range": region})
            assert reply.status_code == 404


async def test_commands_are_validated_and_survive_a_restart(tmp_path: Path) -> None:
    async with started(tmp_path) as (service, _):
        await service.record("box.seen", box=BOX)
        send = mqtt_speakers.command
        assert await send(service, BOX, "speaker", b"25 %")
        assert await send(service, BOX, "led", b"dimmed")
        assert await send(service, BOX, "skip", b"OFF")
        before = (await service.boxes.list(service))[0]
        assert (before.speaker, before.led, before.skip) == (0, 2, False)
        for field, payload in (
            ("speaker", b"0"),
            ("speaker", b"200 %"),
            ("led", b"\xff"),
            ("skip", b"on"),
            ("enabled", b"OFF"),
            ("name", b"x"),
            ("cloud", b"ON"),
        ):
            assert not await send(service, BOX, field, payload)
        assert not await send(service, "Box-unknown", "speaker", b"50 %")
        assert (await service.boxes.list(service))[0] == before
        assert len(await service.boxes.list(service)) == 1
    async with started(tmp_path) as (service, _):
        after = (await service.boxes.list(service))[0]
        assert (after.speaker, after.led, after.skip) == (0, 2, False)
        # Settings from the manufacturer's cloud win, so a local change would be misleading.
        await service.boxes.update(service, BOX, ProfileChange(override_cloud=False))
        assert not await mqtt_speakers.command(service, BOX, "speaker", b"50 %")


async def test_home_assistant_picture_length_and_controls(tmp_path: Path) -> None:
    async with started(tmp_path) as (service, admin):
        key = await add(admin, sample())
        await service.assign(RUID, TagChange(media_id=key))
        await service.record("box.seen", box=BOX)
        service.boxes._live[BOX] = service.boxes._current(BOX)
        service.boxes._live[BOX].ruid = RUID

        async def published(**options: Any) -> dict[str, Any]:
            broker = Broker(hass_id="den", **options)
            return await Publisher(service, broker, "0" * 16, {})._messages()

        state = f"grizzlycloud/boxes/{BOX}/state"
        image = f"grizzlycloud/boxes/{BOX}/image"
        messages = await published()
        values = json.loads(messages[state])
        assert values["title"] and values["duration"] is not None
        assert values["started_at"] is None
        assert image not in messages
        assert not [topic for topic in messages if "/select/" in topic or "/switch/" in topic]
        files = {"file": ("photo.png", photo())}
        assert (await admin.put(f"/api/media/{key}/cover", files=files)).status_code == 200
        messages = await published(controls=True)
        assert messages[image].startswith(b"\xff\xd8")
        prefix = f"homeassistant/%s/den_{BOX}/%s/config"
        picture = json.loads(messages[prefix % ("image", "picture")])
        assert picture["image_topic"] == image and picture["content_type"] == "image/jpeg"
        limit = json.loads(messages[prefix % ("select", "speaker")])
        assert limit["options"] == ["25 %", "50 %", "75 %", "100 %"]
        assert limit["command_topic"] == f"grizzlycloud/boxes/{BOX}/set/speaker"
        assert len({json.loads(m)["unique_id"] for t, m in messages.items() if "/den" in t}) == len(
            [t for t in messages if "/den" in t]
        )
        # Home Assistant rejects long entity IDs (TeddyCloud #549 and #622).
        for topic, message in messages.items():
            if topic.endswith("/config"):
                assert len(json.loads(message)["name"]) <= 24
