"""Delivery checks with a real loopback HTTP endpoint and an optional private test broker."""

import asyncio
import hmac
import json
import os
from pathlib import Path
from typing import Any

import httpx
import paho.mqtt.client as mqtt
import pytest
from aiohttp import web
from grizzlycloud.api import create_app
from grizzlycloud.service import Service


@pytest.fixture
async def library(tmp_path: Path):
    service = Service(tmp_path)
    await service.start()
    try:
        async with httpx.AsyncClient(
            base_url="http://localhost", transport=httpx.ASGITransport(app=create_app(service))
        ) as client:
            yield service, client
    finally:
        await service.close()


URL = "/api/integrations"


async def test_secret_redaction_and_opt_in(library: Any, tmp_path: Path):
    service, client = library
    assert (await client.post(URL + "/test")).status_code == 409
    secret = "test-credential"
    setup = {
        "mqtt": {"host": "localhost", "username": "reader", "password": secret},
        "webhook": {"secret": secret},
    }
    response = await client.put(URL, json=setup)
    assert response.status_code == 200 and secret not in response.text
    assert response.json()["mqtt"]["password_set"]
    assert secret not in (await client.get(URL)).text
    del setup["mqtt"]["password"]
    setup["webhook"] = {}
    assert (await client.put(URL, json=setup)).json()["webhook"]["secret_set"]
    setup["mqtt"]["host"] = "another.local"
    assert (await client.put(URL, json=setup)).status_code == 422
    setup["mqtt"]["password"] = ""
    assert not (await client.put(URL, json=setup)).json()["mqtt"]["password_set"]
    assert (
        await client.put(URL, json=setup, headers={"Origin": "http://elsewhere.test"})
    ).status_code == 403
    for url in [
        "file:///tmp/x",
        "http://host/?key=x",
        f"https://user:{secret}@name.test/path",
        "http://host:no",
    ]:
        response = await client.put(
            URL, json={"webhook": {"url": url, "secret": secret}, "mqtt": {}}
        )
        assert response.status_code == 422 and secret not in response.text
    await service.close()
    await service.start()
    assert service.integrations.view().webhook.secret_set
    assert not service._listeners
    assert secret not in (await client.get("/api/backup")).text


async def test_webhook_signatures_no_redirect_and_detach(library: Any):
    service, client = library
    received: asyncio.Queue[bytes] = asyncio.Queue()
    redirect_hits = []

    async def accept(request: web.Request):
        body = await request.read()
        assert (
            request.headers["X-GrizzlyCloud-Signature"]
            == "sha256=" + hmac.digest(b"example", body, "sha256").hex()
        )
        received.put_nowait(body)
        if request.path == "/redirect":
            raise web.HTTPTemporaryRedirect("/unsafe")
        if request.path == "/unsafe":
            redirect_hits.append(1)
        return web.Response(status=204)

    app = web.Application()
    app.router.add_post("/{name}", accept)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        host = f"http://127.0.0.1:{runner.addresses[0][1]}"
        for path, status in (("/event", "sent"), ("/redirect", "error")):
            config = {
                "mqtt": {},
                "webhook": {"enabled": True, "url": host + path, "secret": "example"},
            }
            assert (await client.put(URL, json=config)).status_code == 200
            assert (await client.post(URL + "/test")).status_code == 202
            assert (
                json.loads(await asyncio.wait_for(received.get(), 5))["kind"] == "integrations.test"
            )
            async with asyncio.timeout(4):
                while service.integrations.status["webhook"] == "ready":
                    await asyncio.sleep(0.01)
            assert service.integrations.status["webhook"] == status
            assert not redirect_hits
        await client.put(URL, json={"mqtt": {}, "webhook": {}})
        assert not service._listeners
    finally:
        await runner.cleanup()


@pytest.mark.skipif(
    "GRIZZLYCLOUD_TEST_MQTT_PORT" not in os.environ, reason="Requires isolated loopback Mosquitto"
)
async def test_mosquitto_delivery(library: Any):
    service, client = library
    loop = asyncio.get_running_loop()
    port = int(os.environ["GRIZZLYCLOUD_TEST_MQTT_PORT"])
    observer = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    messages: asyncio.Queue[tuple[str, bytes]] = asyncio.Queue()

    def receive(client: mqtt.Client, _: Any, msg: mqtt.MQTTMessage) -> None:
        loop.call_soon_threadsafe(messages.put_nowait, (msg.topic, bytes(msg.payload)))

    observer.on_message = receive
    observer.connect("127.0.0.1", port)
    observer.subscribe("#")
    observer.loop_start()

    async def next_topic(suffix: str) -> bytes:
        async with asyncio.timeout(10):
            while True:
                topic, data = await messages.get()
                if topic.endswith(suffix):
                    return data

    try:
        await service.record("box.seen", box="test01")
        result = await client.put(
            URL, json={"mqtt": {"enabled": True, "host": "127.0.0.1", "port": port}, "webhook": {}}
        )
        assert result.status_code == 200
        assert await next_topic("/availability") == b"online"
        state = json.loads(await next_topic("/boxes/test01/state"))
        assert state["online"] and state["playback"] == "unknown"
        discovery = json.loads(await next_topic("/online/config"))
        assert discovery["state_topic"] == "grizzlycloud/boxes/test01/state"
        await client.post(URL + "/test")
        assert json.loads(await next_topic("/events"))["kind"] == "integrations.test"
        observer.publish("homeassistant/status", "online")
        assert json.loads(await next_topic("/online/config")) == discovery
        await client.put(URL, json={"mqtt": {}, "webhook": {}})
        assert await next_topic("/availability") == b"offline"
    finally:
        observer.disconnect()
        observer.loop_stop()
