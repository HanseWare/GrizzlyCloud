"""Loopback-only system telemetry and authenticated administration."""

from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import test_device_cloud
from grizzlycloud import accounts
from grizzlycloud.api import create_app
from grizzlycloud.device import record_rtnl
from grizzlycloud.service import Service
from test_device import RUID, STARTED, VALID
from test_device_cloud import ALTERNATIVE, CLOCK, OFFICIAL, TOKEN, _Lab

lab = test_device_cloud.lab

STATUS = "/api/system/status"
RTNL = "/api/system/rtnl"
USERS = "/api/auth/users"
FIRST = "synthetic-first-passphrase"
SECOND = "synthetic-second-passphrase"
NEW = "synthetic-new-passphrase"


@pytest.fixture
async def service(tmp_path: Path) -> AsyncIterator[Service]:
    instance = Service(tmp_path / "data")
    await instance.start()
    try:
        yield instance
    finally:
        await instance.close()


def _client(transport: httpx.ASGITransport) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=transport, base_url="http://test")


async def _login(client: httpx.AsyncClient, name: str, password: str) -> None:
    response = await client.post("/api/auth/login", data={"username": name, "password": password})
    assert response.status_code == 303


async def test_local_only_endpoints_never_bootstrap_accounts(service: Service) -> None:
    async with _client(httpx.ASGITransport(app=create_app(service))) as api:
        assert (await api.get(USERS)).json() == []
        assert (
            await api.post(USERS + "/new", json={"action": "add", "current": "", "password": FIRST})
        ).status_code == 403
        assert (await api.get(RTNL)).json() == []
        baseline = (await api.get(STATUS)).json()
        assert baseline["state"] == "disabled" and baseline["uptime"] >= 0
        assert baseline["last_error"] is None and baseline["last_http"] is None
        assert not any(baseline[key] for key in ("requests", "responses", "denied", "failures"))
        service.boxes.cloud_limits["lab"] = {"enabled": True}
        service.boxes.cloud_defaults["lab"] = {"enabled": True}
        assert (await api.get(STATUS)).json()["state"] == "disabled"
        service.boxes.diagnostics.listening = True
        assert (await api.get(STATUS)).json()["state"] == "waiting"


async def test_accounts_invalidate_sessions_on_change_and_deletion(
    service: Service, tmp_path: Path
) -> None:
    path = tmp_path / "accounts.json"
    accounts.edit(path, "owner", FIRST)
    transport = httpx.ASGITransport(app=create_app(service, path))
    async with _client(transport) as owner, _client(transport) as other:
        for route in [USERS, STATUS, RTNL]:
            assert (await owner.get(route)).status_code == 401
        endpoint = USERS + "/guest"
        add = {"action": "add", "current": FIRST, "password": SECOND}
        assert (await owner.post(endpoint, json=add)).status_code == 401
        await _login(owner, "owner", FIRST)
        assert (await owner.post(endpoint, json=add)).status_code == 204
        assert (await owner.post(endpoint, json=add)).status_code == 409
        listing = await owner.get(USERS)
        assert listing.headers["cache-control"] == "no-store" and listing.json() == [
            "guest",
            "owner",
        ]
        assert not any(password in path.read_text() for password in (FIRST, SECOND))
        await _login(other, "guest", SECOND)
        assert (await other.get(STATUS)).status_code == 200
        assert (
            await owner.post(endpoint, json={"action": "change", "current": FIRST, "password": NEW})
        ).status_code == 204
        assert (await other.get(STATUS)).status_code == 401
        await _login(other, "guest", NEW)
        assert (
            await owner.post(endpoint, json={"action": "remove", "current": FIRST})
        ).status_code == 204
        assert (await other.get(RTNL)).status_code == 401
        assert (await owner.get(USERS)).json() == ["owner"]
        assert list(accounts._load(path)) == ["owner"]


async def test_password_change_keeps_only_the_acting_session(
    service: Service, tmp_path: Path
) -> None:
    path = tmp_path / "accounts.json"
    accounts.edit(path, "owner", FIRST)
    transport = httpx.ASGITransport(app=create_app(service, path))
    async with _client(transport) as primary, _client(transport) as second:
        await _login(primary, "owner", FIRST)
        await _login(second, "owner", FIRST)
        endpoint = USERS + "/owner"
        assert (
            await primary.post(endpoint, json={"action": "remove", "current": FIRST})
        ).status_code == 409
        assert (
            await primary.post(
                endpoint, json={"action": "change", "current": FIRST, "password": NEW}
            )
        ).status_code == 204
        assert (await primary.get(STATUS)).status_code == 200
        assert (await second.get(STATUS)).status_code == 401
        await _login(second, "owner", NEW)


async def test_admin_requires_reauthentication_and_respects_external_edits(
    service: Service, tmp_path: Path
) -> None:
    path = tmp_path / "accounts.json"
    accounts.edit(path, "owner", FIRST)
    transport = httpx.ASGITransport(app=create_app(service, path))
    async with _client(transport) as api:
        await _login(api, "owner", FIRST)
        endpoint = USERS + "/guest"
        add = {"action": "add", "current": FIRST, "password": SECOND}
        assert (
            await api.post(endpoint, json=add, headers={"Origin": "http://elsewhere.invalid"})
        ).status_code == 403
        assert (await api.post(endpoint, content="x")).status_code == 415
        assert (
            await api.post(endpoint, content="{}", headers={"Content-Type": "application/json"})
        ).status_code == 400
        assert (await api.post(endpoint, json={**add, "password": "short"})).status_code == 400
        assert (await api.post(endpoint, json={**add, "current": SECOND})).status_code == 403
        assert (await api.post(endpoint, json={**add, "action": "change"})).status_code == 409
        assert (await api.post(USERS + "/invalid%20name", json=add)).status_code == 400
        assert list(accounts._load(path)) == ["owner"]
        accounts.edit(path, "offline", NEW)
        current = path.read_bytes()
        assert (await api.post(endpoint, json=add)).status_code == 409
        assert path.read_bytes() == current


async def test_rtnl_cursor_tracks_decoded_events_only(service: Service) -> None:
    async with _client(httpx.ASGITransport(app=create_app(service))) as api:
        await record_rtnl(service, "speaker", VALID)
        await record_rtnl(service, "speaker", STARTED)
        await record_rtnl(service, "speaker", STARTED[:-1] + bytes([127]))
        with pytest.raises(ValueError):
            await record_rtnl(service, "speaker", VALID[:-1])
        lines = (await api.get(RTNL)).json()
        assert [(entry["seq"], entry["kind"], entry["ruid"]) for entry in lines] == [
            (2, "playback.started", RUID),
            (1, "tag.valid", RUID),
        ]
        assert all(set(entry) == {"seq", "at", "box", "kind", "ruid", "detail"} for entry in lines)
        assert (await api.get(RTNL, params={"after": 1})).json() == lines[:1]
        assert (await api.get(RTNL, params={"after": 2})).json() == []
        assert (await api.get(RTNL, params={"after": "invalid"})).status_code == 422
        for n in range(1001):
            service.monitor.trace("speaker", "volume.changed", None, str(n % 4))
        recent = (await api.get(RTNL)).json()
        assert len(recent) == 1000 and recent[0]["seq"] == 1003 and recent[-1]["seq"] == 4


async def test_cloud_counters_follow_real_loopback_mtls_and_do_not_leak_headers(lab: _Lab) -> None:
    baseline = (await lab.api.get(STATUS)).json()
    assert baseline["state"] == "reply" and baseline["last_http"]
    assert baseline["requests"] == baseline["responses"] == 1
    assert baseline["denied"] == 1 and baseline["failures"] == 0
    assert (await lab.box.get("/v2/content/" + ALTERNATIVE)).status_code == 404
    denied = (await lab.api.get(STATUS)).json()
    assert denied["denied"] == 2 and denied["requests"] == 1
    lab.status = 503
    assert (await lab.box.get("/v2/content/" + OFFICIAL)).status_code == 502
    failure = (await lab.api.get(STATUS)).json()
    assert failure["state"] == "failure" and failure["last_error"]
    assert failure["failures"] == 1 and failure["requests"] == failure["responses"] == 2
    lab.status = 200
    assert (await lab.box.get("/v1/time")).content == CLOCK
    recovered = await lab.api.get(STATUS)
    assert recovered.json()["state"] == "reply"
    assert recovered.json()["requests"] == recovered.json()["responses"] == 3
    for secret in (OFFICIAL, ALTERNATIVE, TOKEN, lab.key):
        assert secret not in recovered.text
    await lab.patch(enabled=False)
    assert (await lab.api.get(STATUS)).json()["state"] == "disabled"
