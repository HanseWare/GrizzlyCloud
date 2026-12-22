"""Settings persistence and live effects. All data is local and synthetic."""

import json
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from grizzlycloud import preferences
from grizzlycloud.api import create_app
from grizzlycloud.service import Service
from grizzlycloud.wire import BoxSettings
from httpx import ASGITransport, AsyncClient

API = "/api/settings"


@pytest.fixture
async def service(tmp_path: Path) -> AsyncIterator[Service]:
    service = Service(tmp_path)
    await service.start()
    try:
        yield service
    finally:
        await service.close()


@pytest.fixture
async def admin(service: Service) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(
        transport=ASGITransport(app=create_app(service)), base_url="http://test"
    ) as client:
        yield client


async def test_live_inheritance(service: Service, admin: AsyncClient) -> None:
    service.boxes.defaults = BoxSettings(speaker=1)
    for box in ("custom", "main"):
        await service.record("box.seen", box=box)
    assert (await admin.patch("/api/boxes/custom", json={"speaker": 2})).is_success
    pending = {key: service.boxes.prepare_sync(key, None) for key in ("custom", "main")}
    doc = (await admin.get(API)).json()
    assert doc["defaults"]["speaker"] == 1
    change = {"values": {"speaker": 3}, "revision": doc["revision"]}
    assert (await admin.put(API, json=change)).is_success
    assert (await admin.put(API, json=change)).status_code == 409
    for key, snapshot in pending.items():
        sent = service.boxes.sync_response(key, snapshot, b"").background
        assert sent
        await sent()
    items = {item.id: item for item in await service.boxes.list(service)}
    assert items["main"].speaker == 3 and items["main"].sync.pending
    assert items["custom"].speaker == 2 and not items["custom"].sync.pending
    assert service.boxes.prepare_sync("new", None).values.speaker == 3
    assert (await admin.put(API, json={"values": {"speaker": None}})).is_success
    assert service.boxes.settings("main").speaker == 1
    assert service.boxes.settings("custom").speaker == 2


async def test_persistence_and_shared_catalog(
    service: Service, admin: AsyncClient, tmp_path: Path
) -> None:
    values = {
        "online_seconds": 640,
        "heartbeat_seconds": 10,
        "history_length": 444,
        "import_metadata": False,
        "import_artwork": False,
        "online_covers": True,
        "reverse": True,
        "field2": 4294967295,
        "override_fields": True,
    }
    result = await admin.put(API, json={"values": values})
    assert result.is_success
    assert (await admin.get("/api/catalog/status")).json()["online_covers"]
    await service.close()
    other = Service(tmp_path)
    await other.start()
    try:
        boxes = other.boxes
        assert boxes.online_for.total_seconds() == 640 and boxes.history_length == 444
        assert boxes.heartbeat_seconds == 10
        assert not boxes.import_artwork and not boxes.import_metadata
        assert boxes.settings("new").reverse and boxes.settings("new").field2 == 4294967295
        async with AsyncClient(
            transport=ASGITransport(app=create_app(other)), base_url="http://test"
        ) as client:
            assert (await client.get(API)).json()["values"] == result.json()["values"]
            await client.put("/api/catalog/settings", json={"online_covers": False})
            assert not (await client.get(API)).json()["values"]["online_covers"]
    finally:
        await other.close()


async def test_validation_and_facts(service: Service, admin: AsyncClient) -> None:
    preferences.configure(
        service, admin_port=1029, container=True, accounts=True, web=True, device_port=None
    )
    service.boxes.cloud_limits["private-device"] = {}
    initial = (await admin.get(API)).json()
    assert initial["facts"]["admin_port"] == 1029 and initial["facts"]["cloud_profiles"] == 1
    assert "private-device" not in json.dumps(initial)
    invalid: list[dict[str, object]] = [
        {"accounts": False},
        {"speaker": True},
        {"reverse": 0},
        {"speaker": "2"},
        {"override_fields": 1},
        {"field6": -1},
        {"online_seconds": 60, "heartbeat_seconds": 60},
        {"admin_port": None},
        {"history_length": 99},
        {"auto_update_hours": 170},
        {"unknown": None},
    ]
    for bad in invalid:
        response = await admin.put(API, json={"values": {"skip": False, **bad}})
        assert response.status_code == 422
        assert service.boxes.settings("test").skip
    assert (await admin.get(API)).json() == initial


async def test_custom_model_download(admin: AsyncClient) -> None:
    record = {"title": "Test", "model": "TEST-1", "audio_id": ["14"], "hash": ["b" * 40]}
    response = await admin.post(
        "/api/catalog/import", files={"file": ("custom.json", json.dumps([record]))}
    )
    assert response.is_success
    assert (await admin.get("/api/catalog?custom=true")).json()["total"] == 1
    assert (await admin.get("/api/catalog?custom=false")).json()["total"] == 0
    export = await admin.get("/api/catalog/export/custom")
    assert "tonies.custom.json" in export.headers["content-disposition"]
    assert export.json()[0].items() >= record.items()
    assert "id" not in export.json()[0] and "cover_url" not in export.json()[0]
