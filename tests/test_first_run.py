from pathlib import Path

import httpx
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from grizzlycloud import accounts
from grizzlycloud.api import create_app
from test_management import started

URL = "/api/setup/authority"
PARAMS = {"confirm": "create-new-ca"}
ORIGIN = {"Origin": "http://localhost"}


async def test_new_and_existing(tmp_path: Path) -> None:
    async with started(tmp_path) as (service, c):
        assert (await c.get(URL)).json()["status"] == "available"
        assert (await c.post(URL, json=PARAMS)).status_code == 403
        assert (
            await c.post(
                URL,
                json=PARAMS,
                headers={"Origin": "http://localhost", "Forwarded": "for=client.invalid"},
            )
        ).status_code == 403
        assert (await c.post(URL, json={}, headers=ORIGIN)).status_code == 400
        created = await c.post(URL, json=PARAMS, headers=ORIGIN)
        assert created.status_code == 201
        assert (await c.post(URL, json=PARAMS, headers=ORIGIN)).status_code == 409
        assert not service.boxes.diagnostics.listening
        ca = (await c.get(URL + "/ca.der")).content
        assert (
            x509.load_der_x509_certificate(ca).fingerprint(hashes.SHA256()).hex()
            == created.json()["fingerprint"]
        )
        assert (await c.get(URL + "/ca-key.pem")).status_code == 404
    async with started(tmp_path) as (_, c):
        assert (await c.get(URL + "/ca.der")).content == ca


async def test_protect_existing(tmp_path: Path) -> None:
    async with started(tmp_path) as (_, c):
        folder = tmp_path / "device-certs"
        folder.mkdir()
        (folder / "ca.der").write_bytes(b"untouched")
        assert (await c.get(URL)).json()["status"] == "incomplete"
        assert (await c.post(URL, json=PARAMS, headers=ORIGIN)).status_code == 409
        assert (folder / "ca.der").read_bytes() == b"untouched"


async def test_protected(tmp_path: Path) -> None:
    path = tmp_path / "accounts.json"
    password = "example long passphrase"
    accounts.edit(path, "demo", password)
    async with started(tmp_path) as (service, _):
        app = create_app(service, path)
        async with httpx.AsyncClient(
            base_url="http://localhost", transport=httpx.ASGITransport(app=app)
        ) as c:
            assert (await c.post(URL, json=PARAMS, headers=ORIGIN)).status_code == 401
            await c.post("/api/auth/login", data={"username": "demo", "password": password})
            assert (
                await c.post(URL, json={**PARAMS, "current": "wrong"}, headers=ORIGIN)
            ).status_code == 403
            assert not (tmp_path / "device-certs").exists()
            assert (
                await c.post(URL, json={**PARAMS, "current": password}, headers=ORIGIN)
            ).status_code == 201
