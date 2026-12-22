"""Private route policy and browser setup. No sockets or credential files are used."""

import errno
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest
from cryptography import x509
from grizzlycloud import __main__ as main
from grizzlycloud import authority, certificates, device_cloud, device_setup
from grizzlycloud.device_upstream import Upstream
from grizzlycloud.service import Service
from grizzlycloud.wire import BoxSettings
from test_device_setup import URL, running

MARK = "ab" * 32
BOX = "Box-" + MARK[:12]
PROFILE = "/api/boxes/" + BOX
START = {"host": "127.0.0.1", "port": 4443}
ROUTE = f"""[[route]]
box = "{BOX}"
origin = "https://upstream.invalid"
cert = "unused.pem"
key = "unused.key"
trust = "unused-ca.pem"
start_disabled = true
content_v2 = true
freshness = true
"""


@pytest.fixture
def policy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    route = tmp_path / "synthetic.toml"
    route.write_text(ROUTE, encoding="utf-8")
    monkeypatch.setenv("GRIZZLYCLOUD_UPSTREAM_CONFIG", str(route))
    monkeypatch.delenv("GRIZZLYCLOUD_BOX_MQTT", raising=False)
    monkeypatch.setattr(device_setup, "_addresses", lambda: ["127.0.0.1"])
    return route


@pytest.fixture
def transport(monkeypatch: pytest.MonkeyPatch) -> Mock:
    # Let the real profile store derive an ID from a synthetic public leaf.
    leaf = SimpleNamespace(
        not_valid_before_utc=datetime(2020, 1, 1, tzinfo=UTC),
        not_valid_after_utc=datetime(2099, 1, 1, tzinfo=UTC),
        extensions=x509.Extensions([]),
        fingerprint=lambda _: bytes.fromhex(MARK),
        public_bytes=lambda _: b"-----BEGIN TEST-----",
    )
    monkeypatch.setattr(certificates, "_read", lambda _: leaf)
    monkeypatch.setattr(x509, "load_pem_x509_certificate", lambda _: leaf)
    monkeypatch.setattr(authority, "ensure", authority.Authority)
    monkeypatch.setattr(certificates, "configure", lambda *args, **kwargs: None)
    monkeypatch.setattr(device_setup, "server_context", lambda *args: object())
    context = Mock(return_value=(object(), MARK))
    monkeypatch.setattr(device_cloud, "_context", context)

    @asynccontextmanager
    async def simulated(
        service: Service, context: object, host: str, port: int, settings: BoxSettings
    ) -> AsyncIterator[None]:
        Upstream.from_env(service)
        if port == 4444:
            raise OSError(errno.EADDRINUSE, "simulated bind failure")
        info = service.boxes.diagnostics
        info.listening, info.port = True, port
        try:
            yield
        finally:
            info.listening, info.port = False, None

    monkeypatch.setattr(device_setup, "listen", simulated)
    return context


async def enroll(data: Path, api: httpx.AsyncClient) -> None:
    (data / "device-certs").mkdir()
    result = await api.post(URL + "/speakers", json={"name": "Test", "certificate": "YQ=="})
    assert result.status_code == 200 and result.json()["boxes"][0]["id"] == BOX


async def test_profile_between_preview_live_stop_and_restart(
    tmp_path: Path, policy: Path, transport: Mock
) -> None:
    data = tmp_path / "data"
    async with running(data) as (service, api):
        await enroll(data, api)
        first = (await api.get("/api/boxes")).json()[0]["cloud"]
        assert first["configured"] and not first["policy"]["enabled"]
        assert (await api.patch(PROFILE, json={"cloud": {"log": True}})).status_code == 422
        choice = {"cloud": {"enabled": True, "freshness": False}}
        assert (await api.patch(PROFILE, json=choice)).status_code == 200
        assert service.boxes.cloud_policy(BOX)["content_v2"]
        assert not service.boxes.diagnostics.cloud_enabled
        transport.assert_not_called()

    async with running(data) as (service, api):
        assert service.boxes.cloud_policy(BOX)["enabled"]
        transport.assert_not_called()
        failed = await api.post(URL + "/start", json={**START, "port": 4444})
        assert failed.status_code == 409 and failed.json()["detail"] == "port_in_use"
        assert not service.boxes.diagnostics.cloud_enabled
        assert (await api.post(URL + "/start", json=START)).json()["listening"]
        assert service.boxes.diagnostics.cloud_enabled
        assert not service.boxes.cloud_policy(BOX)["freshness"]
        assert (await api.patch(PROFILE, json={"enabled": False})).status_code == 200
        assert not service.boxes.diagnostics.cloud_enabled

    async with running(data) as (service, api):
        assert service.boxes.diagnostics.listening
        assert not service.boxes.diagnostics.cloud_enabled
        assert (await api.patch(PROFILE, json={"enabled": True})).status_code == 200
        assert service.boxes.diagnostics.cloud_enabled
        policy.write_text(ROUTE + "enabled = false\n", encoding="utf-8")
        assert not (await api.post(URL + "/stop", json={})).json()["listening"]
        assert not service.boxes.diagnostics.cloud_enabled
        assert not service.boxes.cloud_policy(BOX)["enabled"]
        assert (await api.post(URL + "/start", json=START)).status_code == 200
        assert not service.boxes.diagnostics.cloud_enabled

    policy.write_text(ROUTE, encoding="utf-8")
    async with running(data) as (service, api):
        assert service.boxes.diagnostics.cloud_enabled
        assert not service.boxes.cloud_policy(BOX)["freshness"]
        removed = await api.post(URL + "/speakers/remove", json={"fingerprint": MARK})
        assert not removed.json()["listening"]
        assert not service.boxes.diagnostics.cloud_enabled


async def test_private_errors_allow_admin_recovery(
    tmp_path: Path, policy: Path, transport: Mock, caplog: pytest.LogCaptureFixture
) -> None:
    data = tmp_path / "data"
    policy.write_text("invalid = [", encoding="utf-8")
    async with running(data) as (service, api):
        assert (await api.get(URL)).json()["error"] == "upstream_config"
        assert not service.boxes.cloud_limits
        await enroll(data, api)
        failed = await api.post(URL + "/start", json=START)
        assert failed.status_code == 409 and failed.json()["detail"] == "upstream_config"
        transport.assert_not_called()
        policy.write_text(ROUTE, encoding="utf-8")
        assert (await api.post(URL + "/start", json=START)).json()["listening"]

    transport.side_effect = FileNotFoundError(errno.ENOENT, "missing", "private-path.pem")
    async with running(data) as (service, api):
        state = (await api.get(URL)).json()
        assert state["error"] == "upstream_config" and not state["listening"]
        assert service.boxes.cloud_limits[BOX]["content_v2"]
        assert not service.boxes.diagnostics.cloud_enabled
        transport.side_effect = ValueError("private-path.pem")
        retry = await api.post(URL + "/start", json=START)
        assert retry.status_code == 409 and retry.json()["detail"] == "upstream_config"
        assert "private-path.pem" not in retry.text + caplog.text
        assert str(policy) not in caplog.text
        transport.side_effect = None
        assert (await api.post(URL + "/start", json=START)).json()["error"] is None
        policy.unlink()
        stopped = (await api.post(URL + "/stop", json={})).json()
        assert stopped["error"] == "upstream_config"
        assert not service.boxes.cloud_limits


async def test_admin_only_cli_preview(
    tmp_path: Path, policy: Path, transport: Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = tmp_path / "data"
    monkeypatch.setattr(sys, "argv", ["grizzlycloud", "--data", str(data)])
    observed: list[Service] = []

    async def serve(self: object) -> None:
        service = observed[0]
        assert service.boxes.cloud_limits[BOX]["content_v2"]
        assert not service.boxes.diagnostics.cloud_enabled
        assert not service.boxes.diagnostics.listening

    def capture(path: Path) -> Service:
        service = Service(path)
        observed.append(service)
        return service

    monkeypatch.setattr(main, "Service", capture)
    monkeypatch.setattr(main.uvicorn.Server, "serve", serve)
    await main.run(main.arguments())
    assert len(observed) == 1
    transport.assert_not_called()


async def test_second_listener_retains_active_policy(
    tmp_path: Path, policy: Path, transport: Mock
) -> None:
    data = tmp_path / "data"
    service = Service(data)
    await service.start()
    try:
        # Simulate the independent TB2 endpoint, which starts before browser setup.
        policy.write_text(ROUTE.replace("start_disabled = true", "start_disabled = false"))
        Upstream.from_env(service)
        info = service.boxes.diagnostics
        info.listening, info.tb2_port = True, 4445
        async with device_setup.manage(
            service, BoxSettings(), managed=True, container=True
        ) as setup:
            assert info.cloud_enabled
            transport.assert_called_once()
            setup.folder.mkdir()
            speaker = device_setup._Trusted(name="Test", pem="unused")
            await setup.change(
                device_setup._Saved(enabled=True, host="127.0.0.1", port=4443, boxes=[speaker])
            )
            assert info.port == 4443 and info.cloud_enabled
            policy.unlink()
            await setup.change(device_setup._Saved())
            assert info.port is None and info.listening and info.tb2_port == 4445
            assert info.cloud_enabled and service.boxes.cloud_policy(BOX)["enabled"]
    finally:
        await service.close()
