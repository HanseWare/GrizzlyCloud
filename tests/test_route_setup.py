import tomllib
from pathlib import Path

import pytest
from grizzlycloud.device_upstream import Upstream
from grizzlycloud.service import Service
from test_integration import _identity

from lab.upstream import create, render


def test_route_profile_is_private_and_inactive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cert, key = _identity(tmp_path, "speaker")
    trust, _ = _identity(tmp_path, "trusted")
    settings = render(cert=cert, key=key, trust=trust, origin="https://localhost")
    assert "PRIVATE KEY" not in settings
    path = tmp_path / "upstream.toml"
    create(path, settings)
    with pytest.raises(FileExistsError):
        create(path, "overwrite")
    parsed = tomllib.loads(path.read_text(encoding="utf-8"))["route"][0]
    assert parsed["start_disabled"] and not parsed["log"] and not parsed["claim"]
    monkeypatch.setenv("GRIZZLYCLOUD_UPSTREAM_CONFIG", str(path))
    app = Service(tmp_path)
    upstream = Upstream.from_env(app)
    box = parsed["box"]
    assert box in upstream.sources and app.boxes.cloud_limits[box]["freshness"]
    assert not any(app.boxes.cloud_policy(box).values())
    assert not app.boxes.cloud_limits[box]["ota_delivery"]
    with pytest.raises(ValueError):
        render(cert=cert, key=key, trust=trust, origin="http://example.test")


def test_portable_offline_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from grizzlycloud.cloud_setup import check

    cert, key = _identity(tmp_path, "speaker")
    trust, other = _identity(tmp_path, "trusted")
    settings = render(
        cert=cert,
        key=key,
        trust=trust,
        relative_to=tmp_path,
        ruids=["AAAAAAAAAA0304E0", "aaaaaaaaaa0304e0"],
    )
    route = tomllib.loads(settings)["route"][0]
    assert route["cert"] == cert.name and route["key"] == key.name
    assert route["progressive_cache"] and not route["stream_content"]
    assert route["ruids"] == ["aaaaaaaaaa0304e0"] and not route["all_tags"]
    config = tmp_path / "upstream.toml"
    create(config, settings)
    monkeypatch.chdir(tmp_path.parent)
    monkeypatch.setattr("socket.getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("127.0.0.1", 443))])
    (line,) = check(config)
    assert "Default off" in line and "explicit list only (1 listed)" in line
    assert "stream and cache" in line and "content_v2, freshness" in line
    assert route["box"] not in line and route["ruids"][0] not in line
    with pytest.raises(ValueError, match="public address"):
        check(config, dns=True)
    key.write_bytes(other.read_bytes())
    with pytest.raises((OSError, ValueError)):
        check(config)


def test_portable_profile_must_be_contained(tmp_path: Path) -> None:
    cert, key = _identity(tmp_path, "speaker")
    trust, _ = _identity(tmp_path, "trusted")
    with pytest.raises(ValueError):
        render(cert=cert, key=key, trust=trust, relative_to=tmp_path / "other")
    direct = render(cert=cert, key=key, trust=trust, stream_content=True)
    route = tomllib.loads(direct)["route"][0]
    assert route["stream_content"] and not route["progressive_cache"]
