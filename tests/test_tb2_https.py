"""Exercise the dedicated V3 listener with ephemeral identities and local storage."""

import ssl
import sys
from pathlib import Path

import httpx
import pytest
from grizzlycloud import __main__ as main
from grizzlycloud import tb2_https
from test_integration import HOST, _identity
from test_management import RUID, setup, started


async def test_tb2_secure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GRIZZLYCLOUD_UPSTREAM_CONFIG", raising=False)
    cert, key = _identity(tmp_path, "speaker")
    other, otherkey = _identity(tmp_path, "other")
    monkeypatch.setattr(
        sys,
        "argv",
        ["grizzlycloud", "--tb2-host", HOST, "--tb2-trust", str(cert), "--create-tb2-certificates"],
    )
    args = main.arguments()
    async with started(tmp_path) as (service, admin):
        await setup(admin)
        credentials = tb2_https.prepare(service, args)
        assert credentials
        public = await admin.get("/api/setup/tb2/ca.der")
        assert public.status_code == 200
        root = tmp_path / "device-certs-tb2" / "ca.pem"
        async with tb2_https.endpoint(service, HOST, 0, *credentials) as port:
            assert (await admin.get("/api/setup/tb2")).json()["port"] == port
            url = f"https://{HOST}:{port}"
            for identity in [None, (other, otherkey), (cert, key)]:
                ctx = ssl.create_default_context(cafile=str(root))
                if identity:
                    ctx.load_cert_chain(*identity)
                async with httpx.AsyncClient(base_url=url, verify=ctx, trust_env=False) as c:
                    path = "/v3/content-meta/" + RUID
                    if not identity or identity[0] == other:
                        with pytest.raises(httpx.HTTPError):
                            await c.get(path)
                        continue
                    response = await c.get(path)
                    assert response.status_code == 200
                    assert (
                        await c.get("/v3/chapter/" + response.json()["content"][0]["name"])
                    ).content.startswith(b"OggS")
                    assert (await c.get("/api/state")).status_code == 404
                    assert (await c.get("/v1/time")).status_code == 404
        assert service.boxes.diagnostics.tb2_port is None
        assert not service.boxes.diagnostics.listening
