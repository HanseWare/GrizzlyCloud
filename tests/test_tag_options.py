"""Exercise tag policy through the administration API, device application and ZIPs."""

import json
import ssl
from pathlib import Path

import pytest
from fastapi import Request
from grizzlycloud.device_cloud import Source
from grizzlycloud.device_upstream import Upstream
from grizzlycloud.wire import BoxSettings, inventory_payload, marked_items
from test_box_profiles import client
from test_management import RUID, TAG, bundle, sample, setup, started


async def test_live_requires_available_audio_and_unchanged_id(tmp_path: Path) -> None:
    async with started(tmp_path) as (service, admin):
        key = await setup(admin)
        query = inventory_payload({RUID: 2345})
        async with client(service, "one", BoxSettings()) as speaker:

            async def marks() -> set[str]:
                response = await speaker.post("/v1/freshness-check", content=query)
                assert response.status_code == 200
                return marked_items(response.content)

            assert not await marks()
            assert (await admin.put(TAG, json={"live": "false"})).status_code == 422
            await admin.put(TAG, json={"live": True, "nocloud": True})
            assert await marks() == {RUID}
            status = (await admin.put(TAG, json={"name": "Daytime"})).json()
            assert status["live"] and status["nocloud"] and not status["claimed"]
            result = await speaker.get(
                "/v1/claim/" + RUID, headers={"Authorization": "BD " + "0" * 64}
            )
            assert result.status_code == 204
            assert (await service.state()).tags[0].claimed
            (service._files / f"{key}.taf").unlink()
            assert not await marks()
            await admin.put(TAG, json={"media_id": None})
            assert not await marks()


async def test_disabled_tag_before_remote_selection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = "ca120201000304e0"
    remote = Upstream()
    source = Source(
        "https://offline.invalid", ssl.create_default_context(), "fixture", {RUID, other}, 60, False
    )
    request = Request({"type": "http", "headers": [], "state": {"box_id": "fixture"}})
    observed = []

    async def check(src: Source, req: Request, entries: dict[str, int]) -> bytes:
        observed.append(entries)
        return b""

    monkeypatch.setattr(remote, "route", lambda *args: source)
    monkeypatch.setattr(remote, "_check", check)
    async with started(tmp_path) as (service, admin):
        monkeypatch.setattr(
            service.boxes, "cloud_policy", lambda box: {"content_v2": True, "all_tags": False}
        )
        assert await remote.title(service, request, "content_v2", RUID) is source
        await admin.put(TAG, json={"nocloud": True})
        for action in ("content_v2", "claim"):
            assert await remote.title(service, request, action, RUID) is None
        await remote.updates(service, request, inventory_payload({RUID: 100, other: 200}))
        assert observed == [{other: 200}]
        await admin.put(TAG, json={"nocloud": False})
        assert await remote.title(service, request, "claim", RUID) is source


async def test_sidecar_and_backup(tmp_path: Path) -> None:
    flags = {"live": True, "nocloud": True, "claimed": True}
    legacy = bundle(
        {
            "library/story.taf": sample(),
            "content/" + RUID[:8] + "/" + RUID[8:] + ".json": json.dumps(
                {**flags, "source": "lib://story.taf", "cloud_auth": "not-for-export"}
            ).encode(),
        }
    )
    async with started(tmp_path / "one") as (service, admin):
        response = await admin.post(
            "/api/import/teddycloud?preview=false", files={"file": ("test.zip", legacy)}
        )
        assert response.status_code == 200
        archived = (await admin.get("/api/backup")).content
        assert b"not-for-export" not in archived
    async with started(tmp_path / "two") as (service, admin):
        data = {"file": ("backup.zip", archived)}
        assert (await admin.post("/api/restore?preview=false", files=data)).status_code == 200
        tag = (await service.state()).tags[0]
        assert tag.live and tag.nocloud and tag.claimed
        await admin.put(TAG, json={"live": False})
        assert (await admin.post("/api/restore?preview=false", files=data)).json()["conflicts"]
        assert not (await service.state()).tags[0].live
    async with started(tmp_path / "two") as (service, _):
        tag = (await service.state()).tags[0]
        assert not tag.live and tag.nocloud and tag.claimed
