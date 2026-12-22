"""Decoded RTNL logging uses synthetic events and a private library."""

import logging
from pathlib import Path

import httpx
import pytest
from grizzlycloud import human_log
from grizzlycloud.api import create_app
from grizzlycloud.operations import Monitor
from grizzlycloud.service import Service

URL = "/api/system/rtnl"
SETTINGS = URL + "/settings"
FILE = URL + "/file"


async def test_switches_redaction_and_persistence(tmp_path: Path) -> None:
    service = Service(tmp_path)
    await service.start()
    try:
        async with httpx.AsyncClient(
            base_url="http://localhost", transport=httpx.ASGITransport(app=create_app(service))
        ) as api:
            monitor = service.monitor
            initial = (await api.get(SETTINGS)).json()
            assert initial["settings"]["enabled"] and not initial["settings"]["file"]
            monitor.trace("demo", "playback.started", None, None)
            assert not (tmp_path / "rtnl.log").exists()
            for invalid in [
                {"level": "TRACE"},
                {"enabled": False, "file": True},
                {"file": "../other"},
                {"raw": True},
                {"color": 0},
            ]:
                assert (await api.put(SETTINGS, json=invalid)).status_code == 422
            cfg = {"enabled": True, "file": True, "level": "INFO", "color": False}
            assert (await api.put(SETTINGS, json=cfg)).status_code == 200
            assert logging.getLogger("grizzlycloud").level == logging.INFO
            monitor.trace("private-device", "tag.valid", "private-tag", "secret")
            monitor.trace("demo", "volume.changed", None, "18")
            monitor.trace("demo", "volume.changed", None, "99\nsecret")
            monitor.trace("demo", "playback.audio_id", None, "1234567")
            monitor.trace("demo", "other.secret", None, "private-value")
            response = await api.get(FILE)
            assert response.headers["cache-control"] == "no-store"
            assert "attachment" in response.headers["content-disposition"]
            assert "tag.valid" in response.text and "volume.changed  18" in response.text
            assert len(response.text.splitlines()) == 4
            assert all(
                x not in response.text
                for x in ["private", "secret", "1234567", "99\n", "playback.started"]
            )
            status = (await api.get(SETTINGS)).json()
            assert status["size"] == len(response.content)
            assert status["preview"] == response.text.splitlines()
            assert Monitor(tmp_path).human.settings.model_dump() == cfg
            assert (await api.put(SETTINGS, json={"enabled": False})).status_code == 200
            monitor.trace("demo", "playback.started", None, None)
            assert (await api.get(URL)).json() == []
            assert (await api.get(FILE)).content == response.content
    finally:
        await service.close()


async def test_rotation_and_overflow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(human_log, "LIMIT", 256)
    monitor = Monitor(tmp_path)
    await monitor.human.update(human_log.LogSettings(file=True))
    for n in range(300):
        monitor.trace("demo", "volume.changed", None, str(n))
    await monitor.drain()
    assert monitor.human.dropped == 44
    assert 0 < (tmp_path / "rtnl.log").stat().st_size <= 256
    assert 0 < (tmp_path / "rtnl.log.1").stat().st_size <= 256
    data = await monitor.human.download()
    assert len(data) <= 512 and data.endswith(b"volume.changed  299\n")
    assert b"volume.changed  45\n" not in data
    assert len(list(tmp_path.glob("rtnl.log*"))) == 2


async def test_unexpected_files_and_bad_config_fail_closed(tmp_path: Path) -> None:
    (tmp_path / "logging.json").write_text("invalid")
    (tmp_path / "rtnl.log").write_text("private other data")
    monitor = Monitor(tmp_path)
    assert not monitor.human.settings.enabled
    assert await monitor.human.download() == b""
    monitor.human.previous.mkdir()
    await monitor.human.update(human_log.LogSettings(file=True))
    monitor.trace("test", "ear.up", None, None)
    status = await monitor.human.status()
    assert status.failed and status.dropped == 1
    assert (tmp_path / "rtnl.log").read_text() == "private other data"
