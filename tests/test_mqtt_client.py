"""Exercise actual MQTT 3.1.1 packets on ephemeral loopback sockets."""

import asyncio
import json
import ssl
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from grizzlycloud.api import create_app
from grizzlycloud.mqtt_client import Broker
from grizzlycloud.service import Service
from test_integration import HOST, _identity

URL = "/api/integrations"
RETRY = URL + "/mqtt/retry"


@pytest.fixture
async def api(tmp_path: Path) -> AsyncIterator[tuple[Service, httpx.AsyncClient]]:
    service = Service(tmp_path)
    await service.start()
    try:
        async with httpx.AsyncClient(
            base_url="http://localhost", transport=httpx.ASGITransport(app=create_app(service))
        ) as client:
            yield service, client
    finally:
        await service.close()


class Peer:
    """Respond to CONNECT, SUBSCRIBE and publish handshakes from one test client."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        self.reader = reader
        self.writer = writer

    async def packet(self) -> tuple[int, bytes]:
        async with asyncio.timeout(4):
            kind = (await self.reader.readexactly(1))[0]
            size = 0
            for shift in range(0, 28, 7):
                octet = (await self.reader.readexactly(1))[0]
                size |= (octet & 127) << shift
                if octet < 128:
                    break
            return kind, await self.reader.readexactly(size)

    async def accept(self, code: int = 0) -> bytes:
        kind, body = await self.packet()
        assert kind == 16 and body.startswith(b"\x00\x04MQTT\x04")
        self.writer.write(b"\x20\x02\x00" + bytes([code]))
        return body

    async def publication(self, suffix: str) -> tuple[int, bytes]:
        async with asyncio.timeout(4):
            while True:
                kind, body = await self.packet()
                if kind == 0x62:
                    self.writer.write(b"\x70\x02" + body)
                    continue
                assert kind >> 4 == 3
                end = 2 + int.from_bytes(body[:2])
                topic = body[2:end].decode()
                qos = (kind >> 1) & 3
                if qos:
                    self.writer.write(bytes([0x40 if qos == 1 else 0x50, 2]) + body[end : end + 2])
                    end += 2
                if topic.endswith(suffix):
                    return kind & 7, body[end:]


class Loopback:
    def __init__(self) -> None:
        self.connections: asyncio.Queue[Peer] = asyncio.Queue()
        self.writers: list[asyncio.StreamWriter] = []
        self.port = 0

    async def start(self, tls: ssl.SSLContext | None = None) -> None:
        def receive(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            self.writers.append(writer)
            self.connections.put_nowait(Peer(reader, writer))

        self.server = await asyncio.start_server(receive, HOST, 0, ssl=tls)
        self.port = self.server.sockets[0].getsockname()[1]

    async def peer(self) -> Peer:
        return await asyncio.wait_for(self.connections.get(), 4)

    def settings(self, **kwargs: Any) -> dict[str, Any]:
        return {"mqtt": dict(enabled=True, host=HOST, port=self.port, **kwargs), "webhook": {}}


@pytest.fixture
async def broker() -> AsyncIterator[Loopback]:
    local = Loopback()
    try:
        yield local
    finally:
        for writer in local.writers:
            writer.close()
        local.server.close()
        await local.server.wait_closed()


async def wait_status(service: Service, expected: str) -> None:
    async with asyncio.timeout(4):
        while service.integrations.status["mqtt"] != expected:
            await asyncio.sleep(0.01)


async def test_custom_identity_delivery_and_birth(api: Any, broker: Loopback) -> None:
    service, client = api
    await service.record("box.seen", box="box01")
    await broker.start()
    setup = broker.settings(
        identification="test-id",
        qos=2,
        hass_id="den",
        hass_name="Reading room",
        topic="lab",
        retain_will=False,
    )
    assert (await client.put(URL, json=setup)).status_code == 200
    peer = await broker.peer()
    body = await peer.accept()
    assert body[7] == 0x16  # clean session, will at QoS 2, no will retention
    assert b"test-id" in body and b"lab/availability" in body and b"offline" in body
    kind, body = await peer.packet()
    assert kind == 0x82 and body.endswith(b"homeassistant/status\x02")
    peer.writer.write(b"\x90\x03" + body[:2] + b"\x02")
    assert await peer.publication("/availability") == (5, b"")
    assert await peer.publication("/availability") == (4, b"online")
    flags, discovery = await peer.publication("/den/connection/config")
    assert flags == 5 and json.loads(discovery)["device"]["name"] == "Reading room"
    assert json.loads((await peer.publication("/box01/state"))[1])["online"]
    _, sensor = await peer.publication("/den_box01/online/config")
    entity = json.loads(sensor)
    assert entity["state_topic"] == "lab/boxes/box01/state"
    assert entity["device"]["via_device"] == "den"
    assert entity["qos"] == 2 and entity["unique_id"] == "den_box01_online"
    assert (await client.post(URL + "/test")).status_code == 202
    flags, data = await peer.publication("lab/events")
    assert flags == 4 and json.loads(data)["kind"] == "integrations.test"
    peer.writer.write(b"\x30\x1c\x00\x14homeassistant/statusonline")
    assert await peer.publication("/den_box01/online/config") == (5, sensor)
    details = (await client.get(URL)).json()["mqtt_status"]
    assert details["client_id"] == "test-id" and details["connected_since"]
    setup["mqtt"]["discovery"] = False
    update = asyncio.create_task(client.put(URL, json=setup))
    assert await peer.publication("/den_box01/online/config") == (5, b"")
    assert await peer.publication("/availability") == (4, b"offline")
    assert (await update).status_code == 200


@pytest.mark.parametrize("pause", [True, False])
async def test_rejected_then_retry(api: Any, broker: Loopback, pause: bool) -> None:
    service, client = api
    await broker.start()
    assert (await client.post(RETRY)).status_code == 409
    setup = broker.settings(disable_on_error=pause, discovery=False, qos=0)
    assert (await client.put(URL, json=setup)).status_code == 200
    peer = await broker.peer()
    await peer.accept(5)
    await wait_status(service, "error")
    details = (await client.get(URL)).json()["mqtt_status"]
    assert details["failures"] == 1 and details["error"] == "rejected"
    assert (details["retry_at"] is None) == pause
    if pause:
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(broker.connections.get(), 1.15)
        assert (await client.post(RETRY)).status_code == 202
    peer = await broker.peer()
    assert (await peer.accept())[7] == 0x26
    assert await peer.publication("/availability") == (1, b"online")
    await wait_status(service, "connected")
    assert (await client.post(RETRY)).status_code == 409
    assert (await client.get(URL)).json()["mqtt_status"]["error"] is None
    peer.writer.close()
    await wait_status(service, "error")
    assert (await client.put(URL, json={"mqtt": {}, "webhook": {}})).status_code == 200
    assert not service._listeners


async def test_ca_verification_and_credentials(api: Any, broker: Loopback, tmp_path: Path) -> None:
    service, client = api
    ca_dir = tmp_path / "mqtt-ca"
    ca_dir.mkdir()
    cert, key = _identity(tmp_path, "local")
    (ca_dir / "trusted.crt").write_bytes(cert.read_bytes())
    wrong, _ = _identity(tmp_path, "other")
    (ca_dir / "wrong.pem").write_bytes(wrong.read_bytes())
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(cert, key)
    await broker.start(tls)
    setup = broker.settings(
        username="user",
        password="sample",
        tls=True,
        tls_ca_file="wrong.pem",
        disable_on_error=True,
        discovery=False,
    )
    assert (await client.put(URL, json=setup)).status_code == 200
    await wait_status(service, "error")
    assert (await client.get(URL)).json()["mqtt_status"]["error"] == "tls"
    del setup["mqtt"]["password"]
    setup["mqtt"]["tls_ca_file"] = "trusted.crt"
    assert (await client.put(URL, json=setup)).status_code == 422
    setup["mqtt"]["password"] = "test"
    assert (await client.put(URL, json=setup)).status_code == 200
    peer = await broker.peer()
    body = await peer.accept()
    assert body.endswith(b"\x00\x04user\x00\x04test")
    assert await peer.publication("/availability") == (3, b"online")
    context = Broker(tls=True, tls_ca_file="trusted.crt").context(tmp_path)
    assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
    await client.post(URL + "/test")
    assert (await peer.publication("/events"))[0] == 0


async def test_invalid_settings_are_redacted(api: Any) -> None:
    _, client = api
    cases: list[dict[str, Any]] = [
        {"qos": 3},
        {"qos": True},
        {"identification": "id/#"},
        {"hass_id": "+/x"},
        {"tls_insecure": True},
        {"tls_ca_file": "local.pem"},
        {"tls": True, "tls_ca_file": "../outside.pem"},
        {"tls": True, "tls_ca_file": "missing.pem", "enabled": True, "host": HOST},
    ]
    for extra in cases:
        body = {"mqtt": {"username": "name", "password": "no-echo", **extra}, "webhook": {}}
        response = await client.put(URL, json=body)
        assert response.status_code == 422 and "no-echo" not in response.text
