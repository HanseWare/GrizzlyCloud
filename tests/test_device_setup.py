"""Browser setup: trust a speaker, open the port, survive restarts and refuse bad input."""

import asyncio
import base64
import json
import socket
import ssl
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
from grizzlycloud import accounts, authority, device_setup
from grizzlycloud.api import create_app
from grizzlycloud.service import Service
from grizzlycloud.wire import BoxSettings
from test_integration import HOST, _identity

URL = "/api/setup/device"
ORIGIN = {"Origin": "http://localhost"}


@asynccontextmanager
async def running(
    path: Path, *, managed: bool = True, users: Path | None = None
) -> AsyncIterator[tuple[Service, httpx.AsyncClient]]:
    service = Service(path)
    await service.start()
    try:
        async with device_setup.manage(service, BoxSettings(), managed=managed, container=False):
            transport = httpx.ASGITransport(app=create_app(service, users))
            async with httpx.AsyncClient(
                transport=transport, base_url="http://localhost", headers=ORIGIN
            ) as client:
                yield service, client
    finally:
        await service.close()


def _port() -> int:
    with socket.socket() as probe:
        probe.bind((HOST, 0))
        return int(probe.getsockname()[1])


def _add(cert: Path, name: str = "Test") -> dict[str, str]:
    return {"name": name, "certificate": base64.b64encode(cert.read_bytes()).decode()}


async def _clock(port: int, ca: Path, cert: Path, key: Path) -> bytes:
    client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    client.check_hostname = False
    client.maximum_version = ssl.TLSVersion.TLSv1_2
    client.load_verify_locations(cafile=str(ca))
    client.load_cert_chain(cert, key)
    try:
        reader, writer = await asyncio.open_connection(HOST, port, ssl=client)
        try:
            writer.write(b"GET /v1/time HTTP/1.1\r\nHost: box\r\n\r\n")
            return await asyncio.wait_for(reader.readline(), 5)
        finally:
            writer.close()
    except OSError:
        return b""


async def test_full_setup_and_restart(tmp_path: Path) -> None:
    data, port = tmp_path / "data", _port()
    first, first_key = _identity(tmp_path, "first")
    second, second_key = _identity(tmp_path, "second")
    begin = {"host": HOST, "port": port}
    async with running(data) as (service, api):
        state = (await api.get(URL)).json()
        assert state["managed"] and state["allowed"] and not state["authority"]
        assert (await api.post(URL + "/start", json=begin)).json()["detail"] == "no_speaker"
        added = await api.post(URL + "/speakers", json=_add(first))
        assert added.status_code == 200 and not added.json()["listening"]
        assert (await api.post(URL + "/start", json=begin)).json()["detail"] == "no_authority"
        assert not (data / "device-certs").exists()
        ca = authority.ensure(data / "device-certs").ca
        opened = (await api.post(URL + "/start", json=begin)).json()
        assert opened["listening"] and opened["enabled"] and opened["error"] is None
        assert (await _clock(port, ca, first, first_key)).startswith(b"HTTP/1.1 200")
        assert await _clock(port, ca, second, second_key) == b""
        assert service.boxes.diagnostics.authenticated == 1
        # Adding a speaker applies to the open port without a restart.
        assert (await api.post(URL + "/speakers", json=_add(second, "B"))).status_code == 200
        assert (await _clock(port, ca, second, second_key)).startswith(b"HTTP/1.1 200")
        shown = (await api.get("/api/certificates")).json()
        assert shown["listening"] and shown["key_check"] == "match"
        assert [c["role"] for c in shown["configured"]].count("trust") == 2
    assert await _clock(port, ca, first, first_key) == b""

    async with running(data) as (_, api):
        state = (await api.get(URL)).json()
        assert state["listening"] and [box["name"] for box in state["boxes"]] == ["Test", "B"]
        mark = {"fingerprint": state["boxes"][0]["fingerprint"]}
        assert (await api.post(URL + "/speakers/remove", json=mark)).json()["listening"]
        assert await _clock(port, ca, first, first_key) == b""
        assert (await _clock(port, ca, second, second_key)).startswith(b"HTTP/1.1 200")
        assert (await api.post(URL + "/speakers/remove", json=mark)).status_code == 404
        assert not (await api.post(URL + "/stop", json={})).json()["listening"]
    async with running(data) as (_, api):
        assert not (await api.get(URL)).json()["listening"]
        mark = {"fingerprint": (await api.get(URL)).json()["boxes"][0]["fingerprint"]}
        assert (await api.post(URL + "/start", json=begin)).json()["listening"]
        last = (await api.post(URL + "/speakers/remove", json=mark)).json()
        assert not last["listening"] and not last["enabled"] and not last["boxes"]


async def test_failed_change_keeps_the_working_port(tmp_path: Path) -> None:
    data, port = tmp_path / "data", _port()
    cert, key = _identity(tmp_path, "speaker")
    ca = authority.ensure(data / "device-certs").ca
    async with running(data) as (_, api):
        await api.post(URL + "/speakers", json=_add(cert))
        await api.post(URL + "/start", json={"host": HOST, "port": port})
        with socket.socket() as other:
            other.bind((HOST, 0))
            other.listen()
            taken = {"host": HOST, "port": other.getsockname()[1]}
            failed = await api.post(URL + "/start", json=taken)
            assert failed.status_code == 409
            assert failed.json()["detail"] in {"port_in_use", "port_denied"}
        state = (await api.get(URL)).json()
        assert state["listening"] and state["port"] == port
        assert (await _clock(port, ca, cert, key)).startswith(b"HTTP/1.1 200")
    # A port taken at startup is reported. The administration stays available.
    # The preceding connection can leave the port in TIME_WAIT on POSIX.
    # create_server allows that rebind while still excluding a second listener.
    with socket.create_server((HOST, port)):
        async with running(data) as (_, api):
            state = (await api.get(URL)).json()
            assert not state["listening"] and state["error"] in {"port_in_use", "port_denied"}


async def test_rejected_input(tmp_path: Path) -> None:
    data = tmp_path / "data"
    cert, key = _identity(tmp_path, "speaker")
    ca = authority.ensure(data / "device-certs").ca
    async with running(data) as (_, api):
        for source, code in ((key, "certificate_invalid"), (ca, "certificate_not_speaker")):
            reply = await api.post(URL + "/speakers", json=_add(source))
            assert reply.status_code == 422 and reply.json()["detail"] == code
        await api.post(URL + "/speakers", json=_add(cert))
        again = await api.post(URL + "/speakers", json=_add(cert))
        assert again.json()["detail"] == "speaker_known"
        for host, code in (("8.8.8.8", "address_public"), ("box.local", "address_invalid")):
            reply = await api.post(URL + "/start", json={"host": host, "port": 443})
            assert reply.status_code == 422 and reply.json()["detail"] == code
        for headers in ({"Origin": "http://evil.example"}, {"Forwarded": "for=10.0.0.9"}):
            assert (await api.post(URL + "/stop", json={}, headers=headers)).status_code == 403
        assert "PRIVATE" not in (data / "device-setup.json").read_text()


async def test_startup_options_and_damaged_settings(tmp_path: Path) -> None:
    async with running(tmp_path / "a", managed=False) as (_, api):
        assert not (await api.get(URL)).json()["managed"]
        reply = await api.post(URL + "/stop", json={})
        assert reply.status_code == 409 and reply.json()["detail"] == "startup_options"
    damaged = tmp_path / "b" / "device-setup.json"
    damaged.parent.mkdir()
    damaged.write_text(json.dumps({"enabled": True, "boxes": [{"name": "x", "pem": "x"}]}))
    before = damaged.read_bytes()
    async with running(tmp_path / "b") as (_, api):
        assert (await api.get(URL)).json()["error"] == "settings_unreadable"
        assert (await api.post(URL + "/stop", json={})).status_code == 409
    assert damaged.read_bytes() == before


async def test_password_required(tmp_path: Path) -> None:
    users, password = tmp_path / "accounts.json", "example long passphrase"
    accounts.edit(users, "demo", password)
    cert, _ = _identity(tmp_path, "speaker")
    async with running(tmp_path / "data", users=users) as (_, api):
        assert (await api.post(URL + "/speakers", json=_add(cert))).status_code == 401
        login = await api.post("/api/auth/login", data={"username": "demo", "password": password})
        if login.status_code >= 400:
            pytest.fail(login.text)
        wrong = await api.post(URL + "/speakers", json={**_add(cert), "current": "wrong"})
        assert wrong.status_code == 403
        done = await api.post(URL + "/speakers", json={**_add(cert), "current": password})
        assert done.status_code == 200 and len(done.json()["boxes"]) == 1
