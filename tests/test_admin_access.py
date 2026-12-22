"""Exercise administration middleware with synthetic ASGI requests only."""

from pathlib import Path

import httpx
from grizzlycloud import accounts
from grizzlycloud.api import create_app
from grizzlycloud.service import Service
from starlette.middleware.trustedhost import TrustedHostMiddleware

POLICY = "/api/system/admin-access"
PUBLIC = "/api/auth/status"
CONFIG = {
    "warn_access": True,
    "on_blacklist_domain": True,
    "domains": ["Test.Invalid.", "test.invalid"],
    "on_crawler": True,
    "on_robots_txt": True,
}
BOT = {"User-Agent": "ExampleBot/1.0 secret-test"}
ORIGIN = {"Origin": "https://sub.TEST.invalid:443"}


def client(path: Path, *, secure: bool = False, login: Path | None = None) -> httpx.AsyncClient:
    app = create_app(Service(path), login)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])
    return httpx.AsyncClient(
        base_url="https://localhost" if secure else "http://localhost",
        transport=httpx.ASGITransport(app=app),
    )


async def test_off_by_default_warn_reject_and_persist(tmp_path: Path) -> None:
    async with client(tmp_path) as api:
        assert (await api.get(PUBLIC, headers=BOT)).status_code == 200
        assert (await api.get(POLICY)).json()["warnings"] == 0
        assert (await api.put(POLICY, json=CONFIG)).json()["settings"]["domains"] == [
            "test.invalid"
        ]
        for headers in [BOT, ORIGIN, {"Referer": "https://test.invalid/path?secret=private"}]:
            assert (await api.get(PUBLIC, headers=headers)).status_code == 200
        assert (await api.get("/robots.txt?name=private")).status_code == 404
        status = await api.get(POLICY)
        summary = status.json()
        assert summary["warnings"] == 4 and summary["blocked"] == 0
        assert summary["last_reason"] == "robots" and summary["last_at"]
        assert "private" not in status.text and "secret-test" not in status.text
        assert status.headers["cache-control"] == "no-store"
        locks = CONFIG | {"lock_access": True}
        assert (await api.put(POLICY, json=locks, headers=BOT)).status_code == 409
        assert (await api.put(POLICY, json=locks)).status_code == 200

    async with client(tmp_path) as api:
        for headers in [BOT, ORIGIN, {"Referer": "https://a.test.invalid/"}]:
            assert (await api.get(PUBLIC, headers=headers)).status_code == 403
        assert (await api.get("/robots.txt?query")).status_code == 403
        assert (
            await api.get(PUBLIC, headers={"Origin": "https://nottest.invalid"})
        ).status_code == 200
        assert (await api.get(PUBLIC, headers={"Referer": "https://[malformed"})).status_code == 200
        assert (await api.get(PUBLIC, headers={"Host": "test.invalid"})).status_code == 400
        assert (await api.get(POLICY)).json()["blocked"] == 4
        assert (await api.put(POLICY, json={})).status_code == 200
        assert (await api.get(PUBLIC, headers=BOT)).status_code == 200


async def test_https_is_independent_and_forwarded_headers_are_ignored(tmp_path: Path) -> None:
    fake = {"X-Forwarded-Proto": "https", "Forwarded": "proto=https"}
    rules = {"https_only": True}
    async with client(tmp_path) as http:
        assert (await http.put(POLICY, json=rules, headers=fake)).status_code == 409
        assert not (await http.get(POLICY, headers=fake)).json()["https"]
    async with client(tmp_path, secure=True) as https:
        assert (await https.put(POLICY, json=rules)).json()["settings"]["https_only"]
        assert (await https.get(PUBLIC)).status_code == 200
    async with client(tmp_path) as http:
        assert (await http.get(PUBLIC, headers=fake)).status_code == 403
        assert (await http.get("/login")).status_code == 403
        assert (await http.put(POLICY, json={})).status_code == 403
    async with client(tmp_path, secure=True) as https:
        assert (await https.put(POLICY, json={})).status_code == 200


async def test_login_and_cross_site_guards_remain_effective(tmp_path: Path) -> None:
    path = tmp_path / "users.json"
    accounts.edit(path, "demo", "synthetic-password")
    async with client(tmp_path, login=path) as api:
        assert (await api.get(POLICY)).status_code == 401
        assert (await api.put(POLICY, json=CONFIG)).status_code == 401
        result = await api.post(
            "/api/auth/login", data={"username": "demo", "password": "synthetic-password"}
        )
        assert result.status_code == 303
        assert (await api.put(POLICY, json=CONFIG, headers=ORIGIN)).status_code == 403
        assert (await api.put(POLICY, json=CONFIG)).status_code == 200
        assert (
            await api.put(POLICY, json={}, headers={"Sec-Fetch-Site": "cross-site"})
        ).status_code == 403


async def test_strict_rules_and_damaged_configuration(tmp_path: Path) -> None:
    async with client(tmp_path) as api:
        invalid = [
            "localhost",
            "127.0.0.1",
            "https://wrong.invalid",
            "*.invalid",
            "a..b",
            "demo.localhost",
        ]
        for domain in invalid:
            body = CONFIG | {"domains": [domain]}
            assert (await api.put(POLICY, json=body)).status_code == 422
        assert (await api.put(POLICY, json={"on_crawler": 1})).status_code == 422
        assert (await api.put(POLICY, json={"domains": ["x" * 17000]})).status_code == 413
        assert (await api.put(POLICY, content=b"{}")).status_code == 415
        assert not (tmp_path / "admin-access.json").exists()
    (tmp_path / "admin-access.json").write_text("invalid")
    async with client(tmp_path) as api:
        assert (await api.get(PUBLIC)).status_code == 503
