"""Retention, cursor pagination and account isolation without a network listener."""

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from grizzlycloud import accounts
from grizzlycloud.api import create_app
from grizzlycloud.notifications import _Exception
from grizzlycloud.service import Service, _Event
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

BASE = "/api/notifications"


@pytest.fixture
async def service(tmp_path: Path) -> AsyncIterator[Service]:
    instance = Service(tmp_path / "library")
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


async def test_history_beyond_live_events_and_stable_pages(
    service: Service, api: AsyncClient
) -> None:
    async with service._transaction() as (_, events):
        events.extend(_Event(kind="media.added", detail=str(i)) for i in range(125))
    assert len((await service.state()).events) == 100
    first = await api.get(BASE + "?limit=100")
    assert first.headers["cache-control"] == "private, no-store"
    page = first.json()
    assert len(page["items"]) == 100 and page["retention"] == 1000
    assert page["next_before"] == page["items"][-1]["id"]
    await service.record("library.changed")
    second = (await api.get(BASE, params={"before": page["next_before"]})).json()
    assert second["next_before"] is None
    assert [int(e["detail"]) for e in page["items"] + second["items"]] == list(reversed(range(125)))
    for params in ("limit=0", "limit=101", "before=-1", "q=" + "a" * 129):
        assert (await api.get(BASE + "?" + params)).status_code == 422


async def test_query_categories_and_markers(service: Service, api: AsyncClient) -> None:
    await service.record("box.seen", box="sample-box")
    await service.record("tag.invalid", box="sample-box", detail="20%_missing")
    await service.record("library.changed", detail="20xy")
    issues = (await api.get(BASE + "?boxes=false&library=false")).json()
    assert [e["kind"] for e in issues["items"]] == ["tag.invalid"]
    assert (await api.get(BASE, params={"q": "%_"})).json()["items"] == issues["items"]
    assert (await api.get(BASE + "?q=INVALID")).json()["items"] == issues["items"]
    assert (await api.get(BASE + "?q=INVALID&issues=false")).json()["items"] == []
    assert (await api.get(BASE + "?box=sample-box&issues=false")).json()["items"][0][
        "kind"
    ] == "box.seen"
    assert (await api.get(BASE + "?issues=false&library=false&boxes=false")).json()["items"] == []
    item = issues["items"][0]["id"]
    mark = BASE + f"/{item}/read"
    for _ in range(2):
        assert (await api.put(mark, json={"read": True})).status_code == 204
    assert len((await api.get(BASE + "?unread_only=true")).json()["items"]) == 2
    await service.record("media.added")
    assert (await api.put(BASE + "/read", json={"through": issues["latest"]})).status_code == 204
    assert (await api.put(mark, json={"read": False})).status_code == 204
    await service.close()
    await service.start()
    unread = (await api.get(BASE + "?unread_only=true")).json()
    assert [event["kind"] for event in unread["items"]] == ["media.added", "tag.invalid"]
    assert (await api.put(mark, json={"read": 1})).status_code == 422
    assert (
        await api.put(BASE + "/read", json={"through": unread["latest"] + 1})
    ).status_code == 422
    assert (await api.put(BASE + "/9999/read", json={"read": True})).status_code == 404
    service.boxes.history_length = 100
    async with service._transaction() as (_, events):
        events.extend(_Event(kind="box.changed") for _ in range(100))
    async with service._sessions() as session:
        assert await session.scalar(select(_Exception.event_id)) is None
    assert (await api.put(mark, json={"read": True})).status_code == 404


async def test_account_markers_are_private(service: Service, tmp_path: Path) -> None:
    path = tmp_path / "test-accounts.json"
    for user in ("one", "two"):
        accounts.edit(path, user, "temporary test phrase")
    transport = ASGITransport(app=create_app(service, path))
    await service.record("media.added")
    for user, expected in (("one", False), ("two", False), ("one", True)):
        async with AsyncClient(transport=transport, base_url="http://localhost") as client:
            assert (await client.get(BASE)).status_code == 401
            await client.post(
                "/api/auth/login", data={"username": user, "password": "temporary test phrase"}
            )
            page = (await client.get(BASE)).json()
            assert page["items"][0]["read"] is expected
            if user == "one":
                assert (
                    await client.put(BASE + "/read", json={"through": page["latest"]})
                ).status_code == 204
            assert (
                await client.put(BASE + "/read", json={"through": 1, "owner": "one"})
            ).status_code == 422
