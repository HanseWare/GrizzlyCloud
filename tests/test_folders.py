"""Synthetic library folder tests against an isolated SQLite database."""

import asyncio
import io
import re
import wave
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from grizzlycloud.api import create_app
from grizzlycloud.folders import MAX_DEPTH, validate_name
from grizzlycloud.service import Service
from httpx import ASGITransport, AsyncClient

API = "/api/folders"


@pytest.fixture
async def service(tmp_path: Path) -> AsyncIterator[Service]:
    service = Service(tmp_path)
    await service.start()
    try:
        yield service
    finally:
        await service.close()


@pytest.fixture
async def api(service: Service) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(
        transport=ASGITransport(app=create_app(service)), base_url="http://test"
    ) as client:
        yield client


async def snapshot(api: AsyncClient) -> dict[str, Any]:
    response = await api.get(API)
    assert response.is_success
    return dict(response.json())


async def create(api: AsyncClient, name: str, parent_id: str | None = None) -> str:
    before = await snapshot(api)
    existing = {row["id"] for row in before["folders"]}
    response = await api.post(
        API, json={"revision": before["revision"], "name": name, "parent_id": parent_id}
    )
    assert response.is_success, response.text
    rows = [row for row in response.json()["folders"] if row["id"] not in existing]
    assert len(rows) == 1 and rows[0]["name"] == validate_name(name)
    assert re.fullmatch("[0-9a-f]{32}", rows[0]["id"])
    return str(rows[0]["id"])


async def change(
    api: AsyncClient, key: str, name: str, parent_id: str | None, expected: int
) -> None:
    before = await snapshot(api)
    response = await api.put(
        f"{API}/{key}", json={"revision": before["revision"], "name": name, "parent_id": parent_id}
    )
    assert response.status_code == expected, response.text
    assert (await snapshot(api)) == (response.json() if expected == 200 else before)


async def remove(api: AsyncClient, key: str, expected: int) -> None:
    before = await snapshot(api)
    response = await api.delete(f"{API}/{key}", params={"revision": before["revision"]})
    assert response.status_code == expected
    assert (await snapshot(api)) == (response.json() if expected == 200 else before)


async def move(api: AsyncClient, keys: list[str], dest: str | None, expected: int = 200) -> None:
    before = await snapshot(api)
    response = await api.post(
        f"{API}/move", json={"revision": before["revision"], "media_ids": keys, "folder_id": dest}
    )
    assert response.status_code == expected, response.text
    assert (await snapshot(api)) == (response.json() if expected == 200 else before)


async def upload(api: AsyncClient, length: int) -> str:
    audio = io.BytesIO()
    with wave.open(audio, "wb") as stream:
        stream.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
        stream.writeframes(bytes(length))
    response = await api.post("/api/media", files={"file": ("test.wav", audio.getvalue())})
    assert response.status_code == 201
    return str(response.json()["id"])


async def test_folders_are_labels(api: AsyncClient) -> None:
    for label in [
        "",
        "  ",
        ".",
        "..",
        "last.",
        "/root",
        r"C:\test",
        "../",
        "a/b",
        "a\tb",
        "a\u202eb",
        "x" * 101,
    ]:
        with pytest.raises(ValueError):
            validate_name(label)
        result = await api.post(API, json={"name": label, "revision": "stale", "parent_id": None})
        assert result.status_code == 422
    assert validate_name("  Cafe\u0301  ") == "Café"
    root = await create(api, "  Straße  ")
    child = await create(api, "Strasse", root)
    await change(api, child, "STRASSE", None, 409)
    await change(api, root, "straße", None, 200)
    await create(api, "Café")
    before = await snapshot(api)
    conflict = await api.post(
        API, json={"name": "Cafe\u0301", "parent_id": None, "revision": before["revision"]}
    )
    assert conflict.status_code == 409
    await change(api, root, "Other", "f" * 32, 404)
    await change(api, "f" * 32, "Other", None, 404)
    await change(api, root, "Other", "bad", 422)
    await change(api, "bad", "Other", None, 422)
    await remove(api, "f" * 32, 404)
    assert (await snapshot(api)) == before


async def test_maximum_depth_including_subtree(api: AsyncClient) -> None:
    root = await create(api, "Top")
    chain = [root]
    for i in range(1, MAX_DEPTH):
        chain.append(await create(api, str(i), chain[-1]))
    current = await snapshot(api)
    deepest = chain[-1]
    result = await api.post(
        API, json={"revision": current["revision"], "parent_id": deepest, "name": "Overflow"}
    )
    assert result.status_code == 422
    await change(api, root, "Cycle", deepest, 409)
    await change(api, root, "Cycle", root, 409)
    branch = await create(api, "Branch")
    leaf = await create(api, "Leaf", branch)
    await change(api, branch, "Too deep", chain[-2], 422)
    await change(api, branch, "Allowed", chain[-3], 200)
    await remove(api, branch, 409)
    await remove(api, leaf, 200)
    await remove(api, branch, 200)


async def test_stale_writes_and_notifications(api: AsyncClient, service: Service) -> None:
    body = {"name": "One", "parent_id": None, "revision": (await snapshot(api))["revision"]}
    async with service.subscribe() as events:
        replies = await asyncio.gather(
            api.post(API, json=body), api.post(API, json={**body, "name": "Two"})
        )
        assert sorted(r.status_code for r in replies) == [200, 409]
        assert events.get_nowait().kind == "library.updated"
        current = await snapshot(api)
        key = current["folders"][0]["id"]
        assert (
            await api.delete(f"{API}/{key}", params={"revision": body["revision"]})
        ).status_code == 409
        assert (await api.put(f"{API}/{key}", json=body)).status_code == 409
        assert (await api.delete(f"{API}/{key}")).status_code == 422
        assert events.empty()
        assert await snapshot(api) == current


async def test_batch_moves_and_media_deletion(api: AsyncClient, service: Service) -> None:
    albums = await create(api, "Albums")
    stories = await create(api, "Stories")
    first = await upload(api, 48000)
    second = await upload(api, 96000)
    assert first != second
    previous_revision = (await snapshot(api))["revision"]
    async with service.subscribe() as events:
        await move(api, [first, second], albums)
        assert events.get_nowait().kind == "library.updated"
        stale = await api.post(
            API + "/move",
            json={"revision": previous_revision, "folder_id": stories, "media_ids": [first]},
        )
        assert stale.status_code == 409 and events.empty()
    assert (await snapshot(api))["assignments"] == {first: albums, second: albums}
    await remove(api, albums, 409)
    await move(api, [first, first], stories, 422)
    await move(api, [], stories, 422)
    await move(api, [first, "f" * 64], stories, 404)
    await move(api, [first], "f" * 32, 404)
    await move(api, [first], None)
    assert (await snapshot(api))["assignments"] == {second: albums}
    await move(api, [first, second], stories)
    await remove(api, albums, 200)
    saved = await snapshot(api)
    assert saved["assignments"] == {first: stories, second: stories}
    await service.close()
    await service.start()
    assert await snapshot(api) == saved
    tag = "/api/tags/ab11223344556677"
    assert (await api.put(tag, json={"media_id": first})).is_success
    assert (await api.delete("/api/media/" + first)).status_code == 409
    assert await snapshot(api) == saved
    assert (await api.put(tag, json={"media_id": None})).is_success
    assert (await api.delete("/api/media/" + first)).status_code == 204
    after = await snapshot(api)
    assert after["assignments"] == {second: stories}
    assert saved["revision"] != after["revision"]
    await move(api, [second], None)
    await remove(api, stories, 200)
    assert (await snapshot(api))["assignments"] == {}
