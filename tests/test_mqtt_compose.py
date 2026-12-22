"""Opt-in local test. Uses an isolated Compose project and the cached image only."""

import asyncio
import json
import os
import secrets
import ssl
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import paho.mqtt.client as mqtt
import pytest
from grizzlycloud.integrations import Settings
from grizzlycloud.service import Service
from test_integration import HOST, _identity

pytestmark = pytest.mark.skipif(
    os.environ.get("GRIZZLYCLOUD_TEST_MQTT_COMPOSE") != "1",
    reason="Requires a local Docker Engine, Compose and cached eclipse-mosquitto:2",
)
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def local(tmp_path: Path) -> Iterator[tuple[int, str]]:
    context = subprocess.check_output(["docker", "context", "show"], text=True).strip()
    docker = ["docker", "--context", context]
    address = subprocess.check_output(
        [*docker, "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"], text=True
    ).strip()
    if not address.startswith(("npipe:////./pipe/", "unix:///")):
        pytest.fail("Only a local Docker socket is supported")
    folder = tmp_path / "broker"
    folder.mkdir()
    cert, key = _identity(folder, "server")
    cert.rename(folder / "server.crt")
    (folder / "ca.crt").write_bytes((folder / "server.crt").read_bytes())
    # Fixtures are short-lived and the parent temp directory is private.
    key.chmod(0o644)
    password = secrets.token_hex(18)
    hashed = subprocess.check_output(
        [
            *docker,
            "run",
            "--pull=never",
            "--rm",
            "-i",
            "--network",
            "none",
            "--read-only",
            "--cap-drop",
            "ALL",
            "--user",
            "1883:1883",
            "--tmpfs",
            "/tmp:mode=1777,noexec,nosuid",
            "--entrypoint",
            "/bin/sh",
            "eclipse-mosquitto:2",
            "-ec",
            "umask 077; cat >/tmp/users; mosquitto_passwd -U /tmp/users >&2; cat /tmp/users",
        ],
        input=f"grizzlycloud:{password}\nhomeassistant:{password}\n".encode(),
    )
    assert password.encode() not in hashed
    (folder / "passwords").write_bytes(hashed)
    env = os.environ | {
        "GRIZZLYCLOUD_MQTT_DIR": str(folder),
        "GRIZZLYCLOUD_MQTT_PORT": "0",
        "COMPOSE_PROFILES": "",
    }
    empty = tmp_path / "empty.env"
    empty.touch()
    compose = [
        *docker,
        "compose",
        "--env-file",
        str(empty),
        "--project-name",
        "mqtt-test-" + secrets.token_hex(8),
        "-f",
        str(ROOT / "compose.yaml"),
        "-f",
        str(ROOT / "compose.mqtt.yaml"),
    ]

    def command(*args: str) -> str:
        return subprocess.check_output([*compose, *args], env=env, text=True, timeout=45).strip()

    assert "mqtt" not in command("config", "--services").splitlines()
    compose.extend(["--profile", "mqtt"])
    try:
        command("up", "--pull", "never", "--no-build", "--no-deps", "-d", "mqtt")
        endpoint = command("port", "mqtt", "8883")
        assert endpoint.startswith(HOST + ":")
        yield int(endpoint.split(":")[1]), password
    finally:
        command("down", "--volumes", "--timeout", "3")


async def test_profile_requires_auth_and_forwards_events(
    local: tuple[int, str], tmp_path: Path
) -> None:
    port, password = local
    ca = tmp_path / "broker" / "ca.crt"
    tls = ssl.create_default_context(cafile=str(ca))
    async with asyncio.timeout(10):
        while True:
            try:
                reader, writer = await asyncio.open_connection(HOST, port, ssl=tls)
                break
            except ConnectionError:
                await asyncio.sleep(0.2)
        writer.write(b"\x10\x10\x00\x04MQTT\x04\x02\x00\x1e\x00\x04anon")
        assert await reader.readexactly(4) == b"\x20\x02\x00\x05"
        writer.close()
        await writer.wait_closed()

    loop = asyncio.get_running_loop()
    inbox: asyncio.Queue[tuple[str, bytes]] = asyncio.Queue()
    observer = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    observer.username_pw_set("homeassistant", password)
    observer.tls_set_context(tls)

    def receive(client: mqtt.Client, _: Any, msg: mqtt.MQTTMessage) -> None:
        loop.call_soon_threadsafe(inbox.put_nowait, (msg.topic, bytes(msg.payload)))

    observer.on_message = receive
    await asyncio.to_thread(observer.connect, HOST, port)
    observer.subscribe([("grizzlycloud/#", 1), ("homeassistant/#", 1)])
    observer.loop_start()

    async def message(suffix: str) -> bytes:
        async with asyncio.timeout(6):
            while True:
                topic, payload = await inbox.get()
                if topic.endswith(suffix):
                    return payload

    data = tmp_path / "library"
    (data / "mqtt-ca").mkdir(parents=True)
    (data / "mqtt-ca" / "broker.crt").write_bytes(ca.read_bytes())
    service = Service(data)
    await service.start()
    try:
        await service.record("box.seen", box="demo")
        settings = Settings.model_validate(
            {
                "mqtt": {
                    "enabled": True,
                    "host": HOST,
                    "port": port,
                    "username": "grizzlycloud",
                    "password": password,
                    "tls": True,
                    "tls_ca_file": "broker.crt",
                },
                "webhook": {},
            }
        )
        await service.integrations.update(settings)
        assert await message("/availability") == b"online"
        assert json.loads(await message("/boxes/demo/state"))["online"]
        entity = json.loads(await message("/online/config"))
        assert entity["state_topic"] == "grizzlycloud/boxes/demo/state"
        observer.publish("homeassistant/status", "online")
        assert json.loads(await message("/online/config")) == entity
        observer.publish("grizzlycloud/events", b"untrusted", qos=1)
        await service.record("integrations.test")
        assert json.loads(await message("/events"))["kind"] == "integrations.test"
        await service.integrations.update(
            Settings.model_validate({"mqtt": {"password": ""}, "webhook": {}})
        )
        assert await message("/availability") == b"offline"
    finally:
        await service.close()
        observer.disconnect()
        await asyncio.to_thread(observer.loop_stop)
