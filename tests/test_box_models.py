"""Temporary SQLite speaker profiles, synthetic metadata and generated images only."""

import io
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from grizzlycloud import box_models
from grizzlycloud.api import create_app
from grizzlycloud.service import Service
from httpx import ASGITransport, AsyncClient
from PIL import Image

BASE = "/api/box-models"
ROW = {
    "id": "01-001",
    "name": "Mint",
    "img_src": "http://example.local/cover.png",
    "crop": [0, -10, 1.3],
}


@pytest.fixture
async def service(tmp_path: Path) -> AsyncIterator[Service]:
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


async def test_box_models_roundtrip_and_conflicts(api: AsyncClient) -> None:
    assert (await api.get(BASE)).json() == {"items": [], "assignments": {}}
    stock = {"id": "11001001", "name": "Sky", "img_src": "https://art.invalid/stock.png"}
    assert (await api.post(BASE + "/import/community", json=[stock])).status_code == 200
    assert (await api.post(BASE + "/import/custom", json=[ROW])).status_code == 200
    assert (await api.post(BASE + "/import/custom", json=[stock])).status_code == 409
    assert (await api.post(BASE + "/import/custom", json=[ROW, ROW])).status_code == 422
    assert (await api.post(BASE + "/import/custom", json=[])).status_code == 200
    for name, row in (("community", stock), ("custom", ROW)):
        result = await api.get(BASE + "/export/" + name)
        assert result.json() == [row]
        assert "attachment" in result.headers["content-disposition"]
    assert (await api.put(BASE + "/11001001", json=stock)).status_code == 409
    assert (await api.delete(BASE + "/11001001")).status_code == 200


async def test_device_assignments_and_art(api: AsyncClient, service: Service) -> None:
    await service.record("box.seen", box="fake-speaker")
    assert (await api.post(BASE, json=ROW)).status_code == 201
    assert (await api.post(BASE, json=ROW)).status_code == 409
    path = BASE + "/01-001"
    link = BASE + "/assignments/fake-speaker"
    assert (
        await api.put(BASE + "/assignments/absent", json={"model": "01-001"})
    ).status_code == 404
    assert (await api.put(link, json={"model": "missing"})).status_code == 404
    assert (await api.put(link, json={"model": "01-001"})).status_code == 200
    assert (await api.delete(path)).status_code == 409
    art = path + "/cover"
    assert (await api.put(art, files={"file": ("img.png", b"bad")})).status_code == 422
    data = io.BytesIO()
    Image.new("RGB", (64, 64), "orange").save(data, "PNG")
    assert (await api.put(art, files={"file": ("img.png", data.getvalue())})).status_code == 200
    change = {**ROW, "name": "Edited"}
    assert (await api.put(path, json=change)).status_code == 200
    await service.close()
    await service.start()
    catalog = (await api.get(BASE)).json()
    assert catalog["assignments"] == {"fake-speaker": "01-001"}
    assert catalog["items"][0]["name"] == "Edited" and catalog["items"][0]["digest"]
    assert (await api.get(art)).headers["content-type"] == "image/jpeg"
    assert (await api.get(BASE + "/export/custom")).json() == [change]
    assert (await api.delete(art)).status_code == 200
    assert (await api.get(art)).status_code == 404
    assert (await api.put(link, json={"model": None})).json()["assignments"] == {}
    assert (await api.delete(path)).status_code == 200
    assert (await api.delete(path)).status_code == 404


@pytest.mark.parametrize(
    "bad",
    [
        {"id": "../x"},
        {"img_src": "javascript:alert(1)"},
        {"img_src": "https://name:pass@example.invalid/x"},
        {"crop": [0, 0, False]},
        {"crop": [0, 0, 0]},
        {"crop": [1, 2]},
        {"name": " "},
        {"secret": "unwanted"},
    ],
)
async def test_invalid_is_atomic(api: AsyncClient, bad: dict[str, object]) -> None:
    response = await api.post(BASE + "/import/custom", json=[ROW, {**ROW, "id": "another", **bad}])
    assert response.status_code == 422
    assert (await api.get(BASE)).json()["items"] == []


async def test_file_bound(api: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(box_models, "MAX_FILE", 8)
    assert (await api.post(BASE + "/import/custom", json=[ROW])).status_code == 413
