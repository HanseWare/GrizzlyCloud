"""Synthetic public-certificate inventory, profile and administrator boundary tests."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from grizzlycloud import accounts, certificates
from grizzlycloud.api import create_app
from grizzlycloud.service import Service
from test_integration import _identity

URL = "/api/certificates"
RAW = {"Content-Type": "application/octet-stream"}


def _public(data: bytes) -> bytes:
    return x509.load_pem_x509_certificate(data).public_bytes(serialization.Encoding.DER)


async def test_public_inventory_and_startup_snapshot(tmp_path: Path) -> None:
    service = Service(tmp_path / "data")
    cert, key = _identity(tmp_path, "synthetic-server")
    client, private = _identity(tmp_path, "synthetic-speaker")
    public = client.read_bytes()
    der = _public(public)
    key_bytes = key.read_bytes()
    leaf = tmp_path / "client.der"
    leaf.write_bytes(der)
    await service.start()
    try:
        certificates.configure(service, cert=cert, key=key, trust=leaf, client=client)
        transport = httpx.ASGITransport(app=create_app(service))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as api:
            response = await api.get(URL)
            assert response.headers["cache-control"] == "no-store"
            assert "synthetic" not in response.text and str(tmp_path) not in response.text
            state = response.json()
            assert state["key_check"] == "match" and state["imported"] == []
            assert state["listening"] is False
            service.boxes.diagnostics.listening = True
            assert (await api.get(URL)).json()["listening"] is True
            service.boxes.diagnostics.listening = False
            server, trust, speaker = state["configured"]
            assert server["role"] == "server" and not server["may_provision"]
            assert trust["role"] == "trust" and speaker["role"] == "client"
            assert speaker["may_provision"] and speaker["trust_relation"] == "pinned"
            assert speaker["status"] == "soon" and speaker["valid_from"] < speaker["valid_to"]
            server_url = URL + "/" + server["fingerprint"]
            assert (await api.delete(server_url)).status_code == 404
            assert (
                await api.post(server_url + "/profile", json={"name": "Test"})
            ).status_code == 422
            for raw in (key_bytes, public + private.read_bytes(), public * 2, der + b"x", b"bad"):
                result = await api.post(URL + "/import", content=raw, headers=RAW)
                assert result.status_code == 422 and raw not in result.content
            assert (
                await api.post(URL + "/import", content=bytes(65537), headers=RAW)
            ).status_code == 413
            assert (await api.post(URL + "/inspect", json={"path": str(key)})).status_code == 415
            assert (await api.post(URL + "/inspect", content=public, headers=RAW)).json()[
                "role"
            ] == "preview"
            assert (await api.get(URL)).json() == state
            for raw in (public, der):
                saved = await api.post(URL + "/import", content=raw, headers=RAW)
                assert saved.json()["fingerprint"] == speaker["fingerprint"]
            assert len((await api.get(URL)).json()["imported"]) == 1
            url = URL + "/" + speaker["fingerprint"]
            assert (await api.get(url + "/pem")).content == public
            for name in ("Studio", "Unwanted replacement"):
                assert (await api.post(url + "/profile", json={"name": name})).status_code == 204
            assert [x.name for x in await service.boxes.list(service)] == ["Studio"]
            assert (await api.delete(url)).status_code == 204
            assert (await api.get(URL)).json() == state
            assert client.read_bytes() == public and key.read_bytes() == key_bytes
    finally:
        await service.close()


async def test_inventory_survives_restart_but_never_grants_trust(tmp_path: Path) -> None:
    cert, _ = _identity(tmp_path, "test-server")
    client, key = _identity(tmp_path, "test-client")
    public = client.read_bytes()
    for first in (True, False):
        service = Service(tmp_path / "data")
        await service.start()
        try:
            if first:
                certificates.configure(service, cert=cert, key=key)
            transport = httpx.ASGITransport(app=create_app(service))
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as api:
                if first:
                    assert (await api.get(URL)).json()["key_check"] == "mismatch"
                    assert (
                        await api.post(URL + "/import", content=public, headers=RAW)
                    ).status_code == 200
                else:
                    state = (await api.get(URL)).json()
                    assert not state["configured"] and state["key_check"] == "absent"
                    [saved] = state["imported"]
                    assert saved["trust_relation"] == "unknown"
                    url = URL + "/" + saved["fingerprint"]
                    assert (await api.get(url + "/pem")).content == public
                    assert (await api.delete(url)).status_code == 204
                    assert (await api.get(url + "/pem")).status_code == 404
        finally:
            await service.close()


async def test_provisioning_refuses_expired_ca_and_server_eku(tmp_path: Path) -> None:
    service = Service(tmp_path / "data")
    await service.start()
    try:
        transport = httpx.ASGITransport(app=create_app(service))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as api:
            now = datetime.now(UTC)
            key = ec.generate_private_key(ec.SECP256R1())
            for kind in ("expired", "ca", "server"):
                leaf = (
                    x509.CertificateBuilder()
                    .subject_name(x509.Name([]))
                    .issuer_name(x509.Name([]))
                    .public_key(key.public_key())
                    .serial_number(x509.random_serial_number())
                    .not_valid_before(now - timedelta(days=365))
                    .not_valid_after(now + timedelta(days=-1 if kind == "expired" else 45))
                    .add_extension(
                        x509.BasicConstraints(ca=kind == "ca", path_length=None), critical=True
                    )
                    .add_extension(
                        x509.ExtendedKeyUsage(
                            [
                                x509.ExtendedKeyUsageOID.SERVER_AUTH
                                if kind == "server"
                                else x509.ExtendedKeyUsageOID.CLIENT_AUTH
                            ]
                        ),
                        critical=False,
                    )
                    .sign(key, hashes.SHA256())
                )
                item = (
                    await api.post(
                        URL + "/import",
                        content=leaf.public_bytes(serialization.Encoding.DER),
                        headers=RAW,
                    )
                ).json()
                assert not item["may_provision"]
                assert (
                    await api.post(
                        URL + "/" + item["fingerprint"] + "/profile", json={"name": "Test"}
                    )
                ).status_code == 422
            assert not await service.boxes.list(service)
    finally:
        await service.close()


async def test_certificate_routes_respect_admin_and_origin_checks(tmp_path: Path) -> None:
    private = tmp_path / "accounts.json"
    password = "only-used-in-this-fixture"
    accounts.edit(private, "admin", password)
    service = Service(tmp_path / "data")
    await service.start()
    try:
        transport = httpx.ASGITransport(app=create_app(service, private))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as api:
            for verb, path in (
                ("GET", ""),
                ("GET", "/test/pem"),
                ("POST", "/import"),
                ("POST", "/test/profile"),
                ("DELETE", "/test"),
            ):
                assert (await api.request(verb, URL + path)).status_code == 401
            await api.post("/api/auth/login", data={"username": "admin", "password": password})
            assert (await api.get(URL)).status_code == 200
            assert (
                await api.post(URL + "/import", headers={"Origin": "http://elsewhere.invalid"})
            ).status_code == 403
    finally:
        await service.close()


async def test_staged_generations_and_atomic_batch(tmp_path: Path) -> None:
    from grizzlycloud import authority

    files = authority.ensure(tmp_path / "synthetic")
    ca = files.ca_der.read_bytes()
    pem = files.cert.read_bytes()
    server = _public(pem)
    service = Service(tmp_path / "data")
    await service.start()
    try:
        app = create_app(service)
        schema = app.openapi()
        assert "get" in schema["paths"][URL + "/{fingerprint}/der"]
        ids = [
            method["operationId"]
            for path in schema["paths"].values()
            for method in path.values()
            if isinstance(method, dict) and "operationId" in method
        ]
        assert len(ids) == len(set(ids))
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as api:
            initial = (await api.get(URL)).json()
            assert initial["staged"] == {} and not initial["configured"]
            batch = URL + "/batch"
            invalid = [("file", ("test.der", ca)), ("file", ("invalid.pem", pem + b"junk"))]
            assert (await api.post(batch, files=invalid)).status_code == 422
            assert (await api.get(URL)).json() == initial
            valid = [("file", ("test.der", ca)), ("file", ("server.pem", pem))]
            result = await api.post(batch, files=valid)
            assert result.status_code == 200
            assert result.headers["cache-control"] == "no-store"
            issuer, leaf = result.json()
            assert issuer["ca_candidate"] and not issuer["server_candidate"]
            assert leaf["server_candidate"] and not leaf["ca_candidate"]
            key = issuer["fingerprint"]
            secondary = leaf["fingerprint"]
            ca_url = f"{URL}/{key}"
            assert (await api.get(ca_url + "/der")).content == ca
            assert (
                'filename="ca.der"'
                in (await api.get(ca_url + "/der")).headers["content-disposition"]
            )
            assert (await api.get(f"{URL}/{secondary}/der")).content == server
            assert (await api.get(f"{URL}/{secondary}/pem")).content == pem
            stage = URL + "/staged/"
            pair = {"ca": key, "server": secondary}
            view = await api.put(stage + "tb2", json=pair)
            assert view.json() == {**pair, "relation": "direct"}
            assert (await api.put(stage + "tb1", json={"ca": key, "server": None})).json()[
                "relation"
            ] == "incomplete"
            assert (
                await api.put(stage + "tb2", json={"ca": secondary, "server": key})
            ).status_code == 422
            assert (await api.put(stage + "tb3", json=pair)).status_code == 422
            assert (
                await api.put(stage + "tb2", json={"ca": "0" * 64, "server": None})
            ).status_code == 404
            assert (await api.delete(ca_url)).status_code == 409
            await service.close()
            await service.start()
            current = (await api.get(URL)).json()
            assert current["staged"]["tb2"] == view.json()
            assert current["staged"]["tb1"]["server"] is None
            assert not current["listening"] and current["configured"] == []
            assert not await service.boxes.list(service)
            for generation in ("tb1", "tb2"):
                assert (
                    await api.put(stage + generation, json={"ca": None, "server": None})
                ).status_code == 200
            assert (await api.delete(ca_url)).status_code == 204
            assert (await api.delete(f"{URL}/{secondary}")).status_code == 204
            assert (await api.get(URL)).json() == initial
    finally:
        await service.close()
