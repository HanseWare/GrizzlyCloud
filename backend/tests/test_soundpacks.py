"""Disposable synthetic user sound packs, with no external media or device connections."""

import io
from collections.abc import AsyncIterator
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from grizzlycloud.api import create_app
from grizzlycloud.service import Service
from httpx import ASGITransport, AsyncClient
from test_media_jobs import _tone

PACK = "/api/sounds/pack"
SLOT = "000000010000000a"
LAST = "0000000300000018"


@pytest.fixture
async def api(tmp_path: Path) -> AsyncIterator[AsyncClient]:
    service = Service(tmp_path)
    await service.start()
    try:
        async with AsyncClient(
            transport=ASGITransport(app=create_app(service)), base_url="http://localhost"
        ) as client:
            yield client
    finally:
        await service.close()


async def _sound(api: AsyncClient, hz: int) -> bytes:
    response = await api.post("/api/media", files={"file": ("sample.wav", _tone(hz))})
    url = "/api/media/" + response.json()["id"]
    sound = (await api.get(url + "/download")).content
    assert (await api.delete(url)).status_code == 204
    return sound


def _zip(entries: dict[str, bytes]) -> bytes:
    output = io.BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return output.getvalue()


async def test_pack_import_export_and_unlink(api: AsyncClient) -> None:
    assert (await api.get(PACK)).status_code == 404
    assert (await api.get(PACK + "?bank=4")).status_code == 422
    sound = await _sound(api, 412)
    data = _zip({"content/00000001/0000000A": sound, "00000003/00000018.taf": sound})
    files = {"files": ("pack.zip", data)}
    response = await api.post(PACK, files=files)
    assert response.status_code == 200
    report = response.json()
    assert [row["slot"] for row in report["entries"]] == [SLOT, LAST]
    assert all(row["status"] == "new" for row in report["entries"])
    assert not (await api.get("/api/state")).json()["media"]
    sample = await api.post(PACK + "?listen=" + SLOT, files=files)
    assert sample.content == sound[4096:]
    assert (await api.post(PACK + "?listen=0000000000000000", files=files)).status_code == 404
    url = PACK + "?revision=" + report["revision"]
    assert (await api.post(url, files=files)).json()["changed"] == 2
    assert (await api.post(url, files=files)).status_code == 409
    again = (await api.post(PACK, files=files)).json()
    assert all(row["status"] == "same" for row in again["entries"])
    assert len((await api.get("/api/state")).json()["media"]) == 1
    exported = await api.get(PACK)
    with ZipFile(io.BytesIO(exported.content)) as archive:
        assert archive.namelist() == ["00000001/0000000A", "00000003/00000018"]
        assert archive.read("00000001/0000000A") == sound
    with ZipFile(io.BytesIO((await api.get(PACK + "?bank=1")).content)) as folder:
        assert folder.namelist() == ["00000001/0000000A"]
    assert (await api.get(PACK + "?bank=2")).status_code == 404
    expected = {row["slot"]: row["previous"] for row in again["entries"]}
    clear = "/api/sounds/unlink"
    stale = await api.post(clear, json={"slots": {**expected, LAST: "a" * 64}})
    assert stale.status_code == 409
    assert (await api.get(PACK + "?bank=1")).status_code == 200
    assert (await api.post(clear, json={"slots": expected})).status_code == 204
    assert (await api.get(PACK)).status_code == 404
    state = (await api.get("/api/state")).json()
    assert len(state["media"]) == 1 and all(not row["media_id"] for row in state["tags"])


async def test_loose_slots_and_conflict_policy(api: AsyncClient) -> None:
    a = await _sound(api, 431)
    b = await _sound(api, 532)
    target = PACK + "?bank=1"
    files = {"files": ("0000000A.taf", a)}
    report = (await api.post(target, files=files)).json()
    assert report["entries"][0]["slot"] == SLOT
    revision = report["revision"]
    await api.post(target + "&revision=" + revision, files=files)
    pair = [("files", ("0000000a", b)), ("files", (LAST + ".taf", b))]
    report = (await api.post(target, files=pair)).json()
    assert [row["status"] for row in report["entries"]] == ["conflict", "new"]
    assert (await api.post(target + "&revision=" + report["revision"], files=pair)).json()[
        "changed"
    ] == 1
    report = (await api.post(target, files=pair)).json()
    url = target + "&replace=true&revision=" + report["revision"]
    assert (await api.post(url, files=pair)).json()["changed"] == 1
    with ZipFile(io.BytesIO((await api.get(PACK)).content)) as archive:
        assert archive.read("00000001/0000000A") == b


async def test_reject_invalid_slot_or_file_before_changes(api: AsyncClient) -> None:
    data = await _sound(api, 440)
    for name in [
        "../00000000",
        "00000019",
        "00000004/00000000",
        "x.wav",
        "00000000.taf",
        "00000001",
    ]:
        payload = _zip({"00000000": data, name: b"bad" if name == "00000001" else data})
        result = await api.post(PACK, files={"files": ("bad.zip", payload)})
        assert result.status_code == 422, name
    assert (await api.get(PACK)).status_code == 404
    assert not (await api.get("/api/state")).json()["media"]
