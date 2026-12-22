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
