"""Native administration TLS, using short-lived credentials and loopback only."""

import argparse
import asyncio
import ssl
import sys
from pathlib import Path

import httpx
import pytest
import uvicorn
from grizzlycloud import __main__ as main
from grizzlycloud import accounts, admin_https
from test_integration import HOST, _identity


def options(monkeypatch: pytest.MonkeyPatch, folder: Path, *params: str) -> argparse.Namespace:
    monkeypatch.delenv("GRIZZLYCLOUD_UPSTREAM_CONFIG", raising=False)
    monkeypatch.setattr(
        sys,
        "argv",
        ["grizzlycloud", "--data", str(folder / "data"), "--web", str(folder / "ui"), *params],
    )
    return main.arguments()


def test_defaults_and_invalid_arguments(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    args = options(monkeypatch, tmp_path)
    listener = admin_https.prepare(args)
    assert listener.context is None
    assert listener.info.admin_port == 8787 and listener.info.https_web_port is None
    assert listener.info.host_url == "http://127.0.0.1:8787"
    assert not args.device_host
    pair = ["--https-port", "8765", "--https-cert", "test.crt", "--https-key", "test.key"]
    for invalid in [
        ["--https-port", "8765"],
        ["--https-key", "test.key"],
        ["--port", "8787", *pair],
        ["--port", "65536"],
        ["--host-url", "https://localhost:8787"],
        [*pair, "--host-url", "https://other.invalid:8765"],
        [*pair, "--host-url", "https://localhost:8765/?x"],
        [*pair, "--host-url", "https://name@localhost:8765"],
        [*pair, "--host-url", "https://localhost:8787"],
    ]:
        with pytest.raises(SystemExit):
            options(monkeypatch, tmp_path, *invalid)


def test_separate_matching_credentials(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    cert, key = _identity(tmp_path, "web")
    _, other = _identity(tmp_path, "other")
    args = options(
        monkeypatch,
        tmp_path,
        "--https-port",
        "8765",
        "--https-cert",
        str(cert),
        "--https-key",
        str(key),
    )
    configured = admin_https.prepare(args)
    assert configured.context and configured.context.minimum_version == ssl.TLSVersion.TLSv1_2
    assert configured.info.host_url == "https://127.0.0.1:8765"
    args.https_key = other
    with pytest.raises(admin_https.WebConfigError):
        admin_https.prepare(args)
    args.https_key = key
    args.key = key
    with pytest.raises(admin_https.WebConfigError):
        admin_https.prepare(args)
    args.key = None
    args.host_url = "https://localhost:8765"
    with pytest.raises(admin_https.WebConfigError):
        admin_https.prepare(args)
    args.host_url = None
    args.web = tmp_path
    with pytest.raises(admin_https.WebConfigError):
        admin_https.prepare(args)


async def test_loopback_https_and_restart(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, unused_tcp_port: int
) -> None:
    cert, key = _identity(tmp_path, "admin")
    users = tmp_path / "accounts.json"
    password = "synthetic-password"
    accounts.edit(users, "demo", password)
    port = str(unused_tcp_port)
    url = f"https://{HOST}:{port}"
    args = options(
        monkeypatch,
        tmp_path,
        "--https-port",
        port,
        "--https-cert",
        str(cert),
        "--https-key",
        str(key),
        "--host-url",
        url,
        "--accounts",
        str(users),
    )
    args.web.mkdir()
    (args.web / "index.html").write_text("private fixture")
    servers: list[uvicorn.Server] = []
    real_server = uvicorn.Server

    def capture(config: uvicorn.Config) -> uvicorn.Server:
        assert config.host == HOST and config.is_ssl and not config.proxy_headers
        server = real_server(config)
        servers.append(server)
        return server

    monkeypatch.setattr(main.uvicorn, "Server", capture)
    task = asyncio.create_task(main.run(args))

    async def ready(index: int) -> None:
        async with asyncio.timeout(12):
            while len(servers) <= index or not servers[index].started:
                if task.done():
                    await task
                    pytest.fail("Server stopped before startup")
                await asyncio.sleep(0.02)

    try:
        await ready(0)
        tls = ssl.create_default_context(cafile=str(cert))
        async with httpx.AsyncClient(base_url=url, verify=tls, trust_env=False) as api:
            assert (await api.get("/api/system/web")).status_code == 401
            assert (await api.get("/login", headers={"Host": "outside.invalid"})).status_code == 400
            login = await api.post(
                "/api/auth/login", data={"username": "demo", "password": password}
            )
            assert login.status_code == 303 and "secure" in login.headers["set-cookie"].lower()
            assert (await api.get("/")).text == "private fixture"
            assert (await api.get("/api/system/web")).json() == {
                "host_url": url,
                "admin_port": unused_tcp_port,
                "https_web_port": unused_tcp_port,
            }
            assert (await api.get("/openapi.json")).json()["servers"] == [{"url": url}]
            assert (await api.get("/api/settings")).json()["facts"]["admin_port"] == unused_tcp_port
            result = await api.put("/api/system/admin-access", json={"https_only": True})
            assert result.status_code == 200 and result.json()["https"]
            assert (
                await api.post(
                    "/api/system/restart",
                    json={"current": password},
                    headers={"Connection": "close"},
                )
            ).status_code == 202
            await ready(1)
            assert (await api.get("/api/system/web")).status_code == 401
            assert (await api.get("/login")).status_code == 200
    finally:
        if servers:
            servers[-1].should_exit = True
        await asyncio.wait_for(task, 10)
