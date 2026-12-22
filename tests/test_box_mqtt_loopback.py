"""Opt-in MQTT 5 round trip against one disposable loopback-only broker."""

import asyncio
import json
import os
import secrets
import ssl
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import paho.mqtt.client as mqtt
import pytest
from grizzlycloud.box_mqtt import bridge
from grizzlycloud.boxes import ProfileChange
from grizzlycloud.service import Service
from paho.mqtt.subscribeoptions import SubscribeOptions
from test_integration import HOST, _identity

pytestmark = pytest.mark.skipif(
    os.environ.get("GRIZZLYCLOUD_TEST_BOX_MQTT") != "1",
    reason="Requires local Docker and cached eclipse-mosquitto:2",
)
ALIAS = "Box-0123456789ab"
REQUEST = "toniebox/mock-serial/settings/request"
DESIRED = "toniebox/mock-serial/settings/desired"


@pytest.fixture
def local_broker(tmp_path: Path) -> Iterator[tuple[Path, int, str]]:
    context = subprocess.check_output(["docker", "context", "show"], text=True).strip()

    def docker(*args: str) -> str:
        return subprocess.check_output(
            ["docker", "--context", context, *args], text=True, timeout=40
        ).strip()

    endpoint = docker("context", "inspect", "--format", "{{.Endpoints.docker.Host}}")
    if not endpoint.startswith(("npipe:////./pipe/", "unix:///")):
        pytest.fail("Only a local Docker socket is supported")
    with tempfile.TemporaryDirectory(dir=tmp_path) as directory:
        root = Path(directory).resolve()
        folder = root / "broker"
        folder.mkdir(mode=0o755)
        cert, _key = _identity(folder, "server")
        account, speaker = secrets.token_hex(24), secrets.token_hex(24)
        (folder / "users").write_text(f"bridge:{account}\nspeaker:{speaker}\n", newline="\n")
        (folder / "acl").write_text(
            f"user bridge\ntopic read {REQUEST}\ntopic write {DESIRED}\n"
            f"user speaker\ntopic read {DESIRED}\ntopic write {REQUEST}\n",
            newline="\n",
        )
        (folder / "broker.conf").write_text(
            "listener 8883\nallow_anonymous false\npersistence false\n"
            "password_file /tmp/users\nacl_file /fixture/acl\ntls_version tlsv1.2\n"
            "certfile /fixture/server.pem\nkeyfile /fixture/server.key\n",
            newline="\n",
        )
        # Container UID 1883 reads only these disposable files under a private parent.
        folder.chmod(0o755)
        for file in folder.iterdir():
            file.chmod(0o644)
        container = docker(
            "run",
            "--pull=never",
            "--rm",
            "--detach",
            "--read-only",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--user=1883:1883",
            "--tmpfs=/tmp:mode=1777,noexec,nosuid",
            "--mount",
            f"type=bind,source={folder},target=/fixture,readonly",
            "--publish",
            f"{HOST}::8883",
            "--entrypoint=/bin/sh",
            "eclipse-mosquitto:2",
            "-ec",
            "umask 077; cat /fixture/users >/tmp/users; mosquitto_passwd -U /tmp/users; "
            "exec mosquitto -c /fixture/broker.conf",
        )
        try:
            address, port = docker("port", container, "8883/tcp").split(":")
            assert address == HOST == "127.0.0.1"
            config = root / "operator.toml"
            config.write_text(
                f'host="{HOST}"\nport={int(port)}\nusername="bridge"\npassword="{account}"\n'
                f'ca_file={json.dumps(str(cert))}\n[[bindings]]\nbox="{ALIAS}"\n'
                'topic_id="mock-serial"\n',
                encoding="utf-8",
            )
            config.chmod(0o600)
            yield config, int(port), speaker
        finally:
            docker("stop", "--time=3", container)
            assert not docker("container", "ls", "--all", "--filter", f"id={container}", "--quiet")
    assert not root.exists()


async def test_settings_round_trip(local_broker: tuple[Path, int, str]) -> None:
    config, port, password = local_broker
    tls = ssl.create_default_context(cafile=str(config.parent / "broker" / "server.pem"))
    async with asyncio.timeout(10):
        while True:
            try:
                _, writer = await asyncio.open_connection(HOST, port, ssl=tls)
                writer.close()
                await writer.wait_closed()
                break
            except ConnectionError:
                await asyncio.sleep(0.1)

    loop = asyncio.get_running_loop()
    inbox: asyncio.Queue[mqtt.MQTTMessage] = asyncio.Queue()
    receipts: asyncio.Queue[tuple[int, int]] = asyncio.Queue()
    speaker = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv5, reconnect_on_failure=False
    )
    speaker.username_pw_set("speaker", password)
    speaker.tls_set_context(tls)

    def receive(client: mqtt.Client, _: Any, message: mqtt.MQTTMessage) -> None:
        loop.call_soon_threadsafe(inbox.put_nowait, message)

    def receipt(client: mqtt.Client, _: Any, mid: int, reason: Any, props: Any) -> None:
        loop.call_soon_threadsafe(receipts.put_nowait, (mid, reason.value))

    async def send(payload: bytes, *, retain: bool = False) -> int:
        sent = speaker.publish(REQUEST, payload, qos=1, retain=retain)
        assert sent.rc == mqtt.MQTT_ERR_SUCCESS
        mid, code = await asyncio.wait_for(receipts.get(), 3)
        assert sent.mid == mid and code in (0, 16)
        return code

    speaker.on_message = receive
    speaker.on_publish = receipt
    service = Service(config.parent / "library")
    await service.start()
    try:
        await service.record("box.seen", box=ALIAS)
        await service.boxes.update(
            service,
            ALIAS,
            ProfileChange(
                speaker=1,
                headphones=2,
                skip=False,
                reverse=True,
                baby_mode=True,
                lightring_brightness=37,
            ),
        )
        await asyncio.to_thread(speaker.connect, HOST, port)
        options = SubscribeOptions(qos=1, retainAsPublished=True)
        assert speaker.subscribe(DESIRED, options=options)[0] == mqtt.MQTT_ERR_SUCCESS
        assert speaker.loop_start() == mqtt.MQTT_ERR_SUCCESS
        # Mosquitto reports MQTT 5 PUBACK 0x10 when no client subscribes. Use
        # oversized probes to observe readiness and shutdown without consuming quota.
        probe = bytes(1025)
        assert await send(probe) == 16
        async with bridge(service, config):
            async with asyncio.timeout(10):
                while await send(probe) == 16:
                    await asyncio.sleep(0.1)
            assert await send(b"retained", retain=True) == 0
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(inbox.get(), 0.3)
            assert await send(b"request") == 0
            message = await asyncio.wait_for(inbox.get(), 5)
            assert message.topic == DESIRED and message.qos == 1 and not message.retain
            assert 0 < getattr(message.properties, "MessageExpiryInterval", 0) <= 10
            body = json.loads(message.payload)
            history = body.pop("settings_history")
            assert body.pop("settings_applied") is False
            assert body == {
                "age_mode": "1+",
                "max_volume": 50,
                "max_headphone_volume": 75,
                "skipping_enabled": False,
                "skipping_direction": "left",
                "lightring_brightness": 37,
            }
            assert history.keys() == body.keys() and all(t > 0 for t in history.values())
            async with asyncio.timeout(5):
                while True:
                    state = await service.state()
                    events = [e for e in state.events if e.kind == "box.settings_published"]
                    if events:
                        break
                    await asyncio.sleep(0.02)
            assert len(events) == 1 and events[0].detail == ALIAS and events[0].box is None
            assert "mock-serial" not in state.model_dump_json()
        async with asyncio.timeout(3):
            while await send(probe) != 16:
                await asyncio.sleep(0.1)
        assert await send(b"after shutdown") == 16
        assert inbox.empty()
    finally:
        speaker.disconnect()
        await asyncio.to_thread(speaker.loop_stop)
        await service.close()
        assert not speaker.is_connected()
