"""Only in-process ASGI, temporary SQLite, generated artwork and stub downloads."""

import asyncio
import io
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from grizzlycloud import figures_backups as backups
from grizzlycloud import figures_fetch as network
from grizzlycloud.api import create_app
from grizzlycloud.service import Service
from httpx import ASGITransport, AsyncClient
from PIL import Image
from sqlalchemy import update

BASE = "/api/catalog"
SETTINGS = BASE + "/settings"
HISTORY = BASE + "/backups"
JOBS = BASE + "/preload"
CONFIRM = {"replace": "personal-catalog"}
TAG = "cdab100080112233"


@pytest.fixture
async def service(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Service]:
    def offline() -> None:
        pytest.fail("No network connections expected")

    monkeypatch.setattr(network, "_connector", offline)
    instance = Service(tmp_path)
    await instance.start()
    try:
        yield instance
    finally:
        await instance.close()


@pytest.fixture
async def api(service: Service) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(
        transport=ASGITransport(app=create_app(service)), base_url="http://localhost"
    ) as client:
        yield client


def _entry(name: str, pic: str = "") -> dict[str, str]:
    return {"model": name, "title": name, "pic": f"https://art.invalid/{pic}.jpg" if pic else ""}


async def _add(api: AsyncClient, *rows: dict[str, str]) -> None:
    result = await api.post(BASE + "/import", files={"file": ("sample.json", json.dumps(rows))})
    assert result.status_code == 200


def _cover() -> dict[str, tuple[str, bytes]]:
    output = io.BytesIO()
    Image.new("RGB", (64, 64), "green").save(output, "PNG")
    return {"file": ("sample.png", output.getvalue())}


async def _done(api: AsyncClient) -> dict[str, Any]:
    async with asyncio.timeout(5):
        while True:
            result = (await api.get(JOBS)).json()
            if result["progress"]["state"] != "running":
                return dict(result)
            await asyncio.sleep(0.01)


async def test_preload_limit_cache_and_backoff(
    api: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    async def download(url: str) -> bytes:
        calls.append(url)
        if url.endswith("/bad.jpg"):
            raise network.DownloadError
        return b"mock JPEG"

    monkeypatch.setattr(network, "fetch_cover", download)
    await _add(
        api,
        _entry("A", "good"),
        _entry("B", "good"),
        _entry("C", "bad"),
        _entry("D", "manual"),
        _entry("E"),
    )
    key = (await api.get(BASE + "?q=D")).json()["items"][0]["id"]
    await api.put(f"{BASE}/{key}/cover", files=_cover())
    assert (await api.post(JOBS, json={})).status_code == 409
    assert (await api.put(SETTINGS, json={"cache_preload": True})).status_code == 409
    await api.put(SETTINGS, json={"online_covers": True})
    for limit in (False, 0, 501, "10"):
        assert (await api.post(JOBS, json={"limit": limit})).status_code == 422
    assert not calls
    assert (await api.post(JOBS, json={"limit": 1})).status_code == 202
    result = await _done(api)
    assert result["progress"] == {
        "state": "completed",
        "done": 1,
        "failed": 0,
        "total": 1,
        "remaining": 1,
    }
    assert result["cached"] == 1 and result["size"] == len(b"mock JPEG")
    await api.post(JOBS, json={})
    assert (await _done(api))["progress"]["failed"] == 1
    await api.post(JOBS, json={})
    assert (await _done(api))["progress"]["total"] == 0
    await api.put(SETTINGS, json={"online_covers": False})
    item = (await api.get(BASE)).json()["items"][0]
    assert (await api.get(item["cover_url"])).content == b"mock JPEG"
    assert calls == ["https://art.invalid/good.jpg", "https://art.invalid/bad.jpg"]


async def test_cancel_duplicate_automatic_restart(
    api: AsyncClient, service: Service, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def wait(url: str) -> bytes:
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()
        raise AssertionError

    monkeypatch.setattr(network, "fetch_cover", wait)
    await api.put(SETTINGS, json={"online_covers": True, "cache_preload": True})
    await service.close()
    await service.start()
    assert (await api.get(JOBS)).json()["automatic"]
    for action in ("cancel", "offline"):
        started.clear()
        cancelled.clear()
        await _add(api, _entry("A", "one"))
        await asyncio.wait_for(started.wait(), timeout=3)
        assert (await api.post(JOBS, json={})).status_code == 409
        if action == "cancel":
            await api.delete(JOBS)
        else:
            await api.put(SETTINGS, json={"online_covers": False})
        assert cancelled.is_set()
        result = await _done(api)
        assert result["progress"]["state"] == "cancelled"
        assert result["automatic"] == (action == "cancel")
        assert result["cached"] == 0


async def test_restore_and_undo_preserve_community(
    api: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def download(url: str, etag: str | None) -> tuple[bytes, None]:
        return json.dumps([_entry("Community")]).encode(), None

    monkeypatch.setattr(network, "fetch_json", download)
    await api.post(BASE + "/refresh")
    item = (await api.get(BASE)).json()["items"][0]
    entry = BASE + "/" + item["id"]
    await api.put(entry + "/override", json={"title": "Edited"})
    await api.put(entry + "/cover", files=_cover())
    await api.put("/api/tags/" + TAG, json={})
    await api.put(BASE + "/tags/" + TAG, json={"figure_id": item["id"]})
    await _add(api, _entry("Personal"))
    await api.put(HISTORY + "/settings", json={"hours": 0, "keep": 1})
    initial = (await api.post(HISTORY)).json()["snapshots"][0]
    assert (initial["entries"], initial["pictures"], initial["links"]) == (2, 1, 1)
    assert (await api.post(HISTORY)).json()["snapshots"] == [initial]
    await api.delete(entry + "/override")
    await api.delete(entry + "/cover")
    await api.put(BASE + "/tags/" + TAG, json={"figure_id": None})
    await _add(api, _entry("Later"))
    restore = HISTORY + f"/{initial['id']}/restore"
    assert (await api.post(restore, json={})).status_code == 422
    undo = (await api.post(restore, json=CONFIRM)).json()["snapshots"]
    assert len(undo) == 1 and undo[0]["id"] != initial["id"]
    assert (await api.get(BASE)).json()["total"] == 2
    edited = (await api.get(entry)).json()
    assert edited["title"] == "Edited" and edited["cover_custom"]
    assert (await api.get(BASE + "/links")).json()["explicit_tags"] == [TAG]
    assert (await api.post(restore, json=CONFIRM)).status_code == 404
    assert (await api.post(HISTORY + f"/{undo[0]['id']}/restore", json=CONFIRM)).status_code == 200
    assert (await api.get(BASE)).json()["total"] == 3
    assert (await api.get(entry)).json() == item


async def test_snapshot_bounds_and_rollback(
    api: AsyncClient, service: Service, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = (await api.post(HISTORY)).json()["snapshots"][0]
    path = HISTORY + "/" + str(original["id"])
    await _add(api, _entry("A"))
    async with service._db.begin() as conn:
        await conn.execute(update(backups.archives).values(data=b"damaged"))
    assert (await api.post(path + "/restore", json=CONFIRM)).status_code == 422
    assert (await api.get(BASE)).json()["total"] == 1
    monkeypatch.setattr(backups, "MAX_BYTES", 10)
    assert (await api.post(HISTORY)).status_code == 413
    assert (await api.delete(path)).status_code == 204
    assert (await api.delete(path)).status_code == 404
    assert (await api.get(HISTORY)).json()["snapshots"] == []


async def test_schedule_restart_prune(api: AsyncClient, service: Service) -> None:
    config = HISTORY + "/settings"
    for hours, keep in [(169, 1), (24, 17), (1, 0), ("24", 1)]:
        assert (await api.put(config, json={"hours": hours, "keep": keep})).status_code == 422
    assert (await api.get(HISTORY)).json()["hours"] == 0
    await _add(api, _entry("A"))
    await api.put(config, json={"hours": 24, "keep": 3})
    async with asyncio.timeout(3):
        while not (await api.get(HISTORY)).json()["snapshots"]:
            await asyncio.sleep(0.01)
    await _add(api, _entry("B"))
    async with service._db.begin() as conn:
        await conn.execute(update(backups.policy).values(checked_at="2000-01-01T00:00:00+00:00"))
    await service.close()
    await service.start()
    async with asyncio.timeout(3):
        while len((await api.get(HISTORY)).json()["snapshots"]) < 2:
            await asyncio.sleep(0.01)
    history = (await api.put(config, json={"hours": 0, "keep": 1})).json()
    assert [r["entries"] for r in history["snapshots"]] == [2]
    assert await backups._tick(service) is None
