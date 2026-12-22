"""Synthetic TB2 MQTT callbacks with no network sockets, credentials or hardware."""

import asyncio
import json
import os
import ssl
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from grizzlycloud import box_mqtt as bridge
from grizzlycloud import tb2
from grizzlycloud.boxes import ProfileChange
from grizzlycloud.service import Service

ALIAS = "Box-0123456789ab"
TOPIC = "toniebox/mock-serial/settings/"
SAMPLE = f"""
host="broker.invalid"
username="test-only"
password="synthetic-example"
[[bindings]]
box="{ALIAS}"
topic_id="mock-serial"
"""
OK = SimpleNamespace(is_failure=False)
DENIED = SimpleNamespace(is_failure=True)


def config(root: Path, text: str = SAMPLE) -> Path:
    path = root / "operator.toml"
    path.write_text(text, encoding="utf-8")
    path.chmod(0o600)
    return path


def test_private_configuration_and_tls(tmp_path: Path) -> None:
    path = config(tmp_path)
    cfg, context = bridge._load(path)
    assert context.minimum_version >= ssl.TLSVersion.TLSv1_2
    assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
    assert cfg.port == 8883 and cfg.bindings[0].topic == TOPIC
    assert "mock-serial" not in repr(cfg) and "synthetic" not in repr(cfg)
    if os.name == "posix":
        path.chmod(0o644)
        with pytest.raises(ValueError):
            bridge._load(path)
    for invalid in (
        SAMPLE.replace("test-only", ""),
        SAMPLE.replace("synthetic-example", ""),
        SAMPLE.replace("mock-serial", "bad/+/topic"),
        SAMPLE.replace(ALIAS, "free-text"),
        SAMPLE.replace("mock-serial", "01:23:45:67:89:ab"),
        SAMPLE + '\n[[bindings]]\nbox="Box-ffffffffffff"\ntopic_id="mock-serial"',
        SAMPLE + f'\n[[bindings]]\nbox="{ALIAS}"\ntopic_id="another"',
        "tls=false\n" + SAMPLE,
        'ca_file="relative.crt"\n' + SAMPLE,
        "X" * 65537,
    ):
        with pytest.raises(ValueError, match="Invalid private") as exc:
            bridge._load(config(tmp_path, invalid))
        assert "mock-serial" not in str(exc.value) and "synthetic" not in str(exc.value)


def mock_broker(monkeypatch: pytest.MonkeyPatch, denied: bool = False) -> MagicMock:
    client = MagicMock()
    monkeypatch.setattr(bridge.mqtt, "Client", MagicMock(return_value=client))
    client.subscribe.return_value = (0, 8)
    client.publish.return_value = SimpleNamespace(rc=0, mid=42)

    def start() -> int:
        client.on_connect(client, None, None, OK, None)
        client.on_subscribe(client, None, 8, [DENIED if denied else OK], None)
        return 0

    client.loop_start.side_effect = start
    return client


def deliver(
    client: MagicMock,
    topic: str = TOPIC + "request",
    *,
    payload: bytes = b"",
    retain: bool = False,
    dup: bool = False,
) -> None:
    client.on_message(
        client, None, SimpleNamespace(topic=topic, payload=payload, retain=retain, dup=dup)
    )


async def test_exact_subscription_rate_and_confirmation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = mock_broker(monkeypatch)
    service = Service(tmp_path / "data")
    await service.start()
    try:
        assert await bridge._settings(service, ALIAS) is None
        await service.record("box.seen", box=ALIAS)
        await service.boxes.update(service, ALIAS, ProfileChange(enabled=False))
        assert await bridge._settings(service, ALIAS) is None
        await service.boxes.update(service, ALIAS, ProfileChange(enabled=True))
        before = await service.state()
        async with bridge.bridge(service, config(tmp_path)):
            async with asyncio.timeout(4):
                while not client.subscribe.called:
                    await asyncio.sleep(0.01)
            client.username_pw_set.assert_called_once_with("test-only", "synthetic-example")
            assert client.tls_set_context.call_args.args[0].check_hostname
            assert client.connect.call_args.kwargs["properties"].MaximumPacketSize == 8192
            [(topic, opts)] = client.subscribe.call_args.args[0]
            assert (
                topic == TOPIC + "request" and opts.retainAsPublished and opts.retainHandling == 2
            )

            def incoming() -> None:
                deliver(client, "toniebox/other/settings/request")
                deliver(client, TOPIC + "desired")
                deliver(client, payload=bytes(1025))
                deliver(client, retain=True)
                deliver(client, dup=True)

            await asyncio.to_thread(incoming)
            await asyncio.sleep(0.02)
            client.publish.assert_not_called()
            for _ in range(10):
                await asyncio.to_thread(deliver, client, payload=b"ignored data")
            async with asyncio.timeout(3):
                while not client.publish.called:
                    await asyncio.sleep(0.01)
            client.publish.assert_called_once()
            sent = client.publish.call_args
            assert (
                sent.args[0] == TOPIC + "desired"
                and sent.kwargs["qos"] == 1
                and not sent.kwargs["retain"]
            )
            assert sent.kwargs["properties"].MessageExpiryInterval == 10
            body = json.loads(sent.args[1])
            assert body["settings_applied"] is False and "settings_history" in body
            assert "ignored" not in str(body) and "mock-serial" not in str(body)
            assert (await service.state()).events == before.events
            await asyncio.to_thread(client.on_publish, client, None, 42, OK, None)
            async with asyncio.timeout(3):
                while (await service.state()).events == before.events:
                    await asyncio.sleep(0.01)
            after = await service.state()
            latest = after.events[0]
            assert (
                latest.kind == "box.settings_published"
                and latest.detail == ALIAS
                and latest.box is None
            )
            assert "mock-serial" not in after.model_dump_json()
            assert before.boxes == after.boxes
        client.disconnect.assert_called_once()
        client.loop_stop.assert_called_once()
    finally:
        await service.close()


async def test_denial_disconnect_timeout_and_stale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg, ctx = bridge._load(config(tmp_path))
    service = MagicMock(spec=Service)
    service.record = AsyncMock()
    denied = mock_broker(monkeypatch, True)
    with pytest.raises(ConnectionError):
        await bridge._Session(service, cfg, ctx).run()
    denied.publish.assert_not_called()
    denied.loop_stop.assert_called_once()

    client = mock_broker(monkeypatch)
    session = bridge._Session(service, cfg, ctx)
    row = cfg.bindings[0]
    session.ready.set()
    desired = AsyncMock(return_value={"value": "x" * 4096})
    monkeypatch.setattr(tb2, "desired", desired)
    await session._reply(row, time.monotonic() - 60)
    desired.assert_not_called()
    await session._reply(row, time.monotonic())
    client.publish.assert_not_called()
    desired.return_value = {"value": True}
    for mid, reason in ((42, DENIED), (43, OK)):
        client.on_publish(client, None, mid, reason, None)
        with pytest.raises(ConnectionError):
            await session._reply(row, time.monotonic())
    monkeypatch.setattr(bridge, "TIMEOUT", 0.05)
    with pytest.raises(TimeoutError):
        await session._reply(row, time.monotonic())
    client.on_disconnect()
    await session._reply(row, time.monotonic())
    assert client.publish.call_count == 3
    service.record.assert_not_called()
