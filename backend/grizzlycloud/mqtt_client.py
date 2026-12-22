"""Opt-in MQTT publisher with per-connection state and Home Assistant discovery."""

import asyncio
import contextlib
import json
import re
import ssl
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import paho.mqtt.client as mqtt
from pydantic import BaseModel, ConfigDict, Field, model_validator

if TYPE_CHECKING:
    from .service import Event, Service


class Broker(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool = False
    host: str = Field(default="", max_length=253, pattern=r"^[a-zA-Z0-9._:-]*$")
    port: int = Field(default=1883, ge=1, le=65535)
    tls: bool = False
    tls_ca_file: str = Field(
        default="", max_length=128, pattern=r"^([a-zA-Z0-9][a-zA-Z0-9_.-]*\.(pem|crt))?$"
    )
    topic: str = Field(default="grizzlycloud", max_length=150, pattern=r"^[\w.-]+(/[\w.-]+)*$")
    discovery: bool = True
    username: str = Field(default="", max_length=200)
    password: str | None = Field(default=None, max_length=1024, repr=False)
    identification: str = Field(default="", max_length=64, pattern=r"^[a-zA-Z0-9_.-]*$")
    qos: int | None = Field(default=None, ge=0, le=2)
    retain_will: bool = True
    disable_on_error: bool = False
    hass_name: str = Field(default="GrizzlyCloud", min_length=1, max_length=80)
    hass_id: str = Field(default="", max_length=64, pattern=r"^[a-zA-Z0-9_-]*$")

    @model_validator(mode="after")
    def check(self) -> "Broker":
        if self.enabled and not self.host:
            raise ValueError("Host required")
        if self.password and not self.username:
            raise ValueError("Username required")
        if not self.hass_name.strip() or not self.hass_name.isprintable():
            raise ValueError("Invalid discovery name")
        if self.tls_ca_file and not self.tls:
            raise ValueError("CA requires TLS")
        return self

    @property
    def endpoint(self) -> tuple[str, int, bool, str, str]:
        return self.host, self.port, self.tls, self.tls_ca_file, self.username

    @property
    def state_qos(self) -> int:
        return 1 if self.qos is None else self.qos

    def context(self, data: Path) -> ssl.SSLContext:
        if not self.tls_ca_file:
            return ssl.create_default_context()
        directory = data.resolve() / "mqtt-ca"
        path = directory / self.tls_ca_file
        if re.fullmatch(r"(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])", self.tls_ca_file.split(".")[0]):
            raise ValueError("Reserved CA filename")
        if path.resolve(strict=True) != path or not path.is_file():
            raise ValueError("Invalid CA file")
        return ssl.create_default_context(cafile=str(path))


class BrokerStatus(BaseModel):
    client_id: str
    discovery_id: str
    failures: int = 0
    connected_since: datetime | None = None
    retry_at: datetime | None = None
    error: str | None = None
    subscription_denied: bool = False


class Publisher:
    def __init__(self, service: "Service", cfg: Broker, instance: str, status: dict[str, str]):
        self.service = service
        self.cfg = cfg
        self.status = status
        self.details = BrokerStatus(
            client_id=cfg.identification or f"bear-{instance}",
            discovery_id=cfg.hass_id or f"grizzlycloud_{instance}",
        )
        self.resume = asyncio.Event()
        self.refresh = asyncio.Event()
        self.birth = False
        self.sent: dict[str, str] = {}
        self.replacement: Broker | None = None

    async def run(self, queue: "asyncio.Queue[Event]") -> None:
        delay = 1
        d = self.details
        while True:
            self.resume.clear()
            self.status["mqtt"] = "connecting"
            d.retry_at = None
            d.subscription_denied = False
            try:
                error = await self._session(queue)
            except ssl.SSLError:
                error = "tls"
            except TimeoutError:
                error = "timeout"
            except (OSError, ValueError):
                error = "connection"
            except ExceptionGroup:
                error = "publish"
            if d.connected_since is not None:
                delay = 1
            d.connected_since = None
            d.failures += 1
            d.error = error
            self.status["mqtt"] = "error"
            if self.cfg.disable_on_error:
                await self.resume.wait()
            else:
                d.retry_at = datetime.now(UTC) + timedelta(seconds=delay)
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self.resume.wait(), delay)
                delay = 1 if self.resume.is_set() else min(30, delay * 2)

    async def _session(self, queue: "asyncio.Queue[Event]") -> str:
        cfg = self.cfg
        loop = asyncio.get_running_loop()
        signals: asyncio.Queue[str] = asyncio.Queue()
        client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=self.details.client_id,
            reconnect_on_failure=False,
        )
        client.max_queued_messages_set(128)
        client.connect_timeout = 4

        def connected(c: mqtt.Client, _: Any, flags: Any, reason: Any, properties: Any) -> None:
            loop.call_soon_threadsafe(
                signals.put_nowait, "rejected" if reason.is_failure else "connected"
            )

        def disconnected(*_: Any) -> None:
            loop.call_soon_threadsafe(signals.put_nowait, "disconnected")

        def received(c: mqtt.Client, _: Any, message: mqtt.MQTTMessage) -> None:
            if message.topic == "homeassistant/status" and message.payload == b"online":
                loop.call_soon_threadsafe(signals.put_nowait, "birth")

        def subscribed(c: mqtt.Client, _: Any, mid: int, reasons: Any, properties: Any) -> None:
            if any(reason.is_failure for reason in reasons):
                loop.call_soon_threadsafe(signals.put_nowait, "denied")

        client.on_connect = connected
        client.on_disconnect = disconnected
        client.on_message = received
        client.on_subscribe = subscribed
        if cfg.username:
            client.username_pw_set(cfg.username, cfg.password or None)
        if cfg.tls:
            try:
                context = await asyncio.to_thread(cfg.context, self.service.data_dir)
            except (OSError, ValueError, RuntimeError):
                return "tls"
            client.tls_set_context(context)
        availability = cfg.topic + "/availability"
        client.will_set(availability, "offline", qos=cfg.state_qos, retain=cfg.retain_will)
        try:
            # Paho's loop_start retries the initial asynchronous connection internally.
            # Connect once in a worker first so stop-on-error also covers that first attempt.
            connecting = asyncio.create_task(
                asyncio.to_thread(client.connect, cfg.host, cfg.port, 30)
            )
            try:
                await asyncio.shield(connecting)
            except asyncio.CancelledError:
                await asyncio.gather(connecting, return_exceptions=True)
                raise
            client.loop_start()
            result = await asyncio.wait_for(signals.get(), 8)
            if result != "connected":
                return result
            self.status["mqtt"] = "connected"
            self.details.connected_since = datetime.now(UTC)
            self.details.error = None
            self.details.failures = 0
            if cfg.discovery:
                client.subscribe("homeassistant/status", qos=cfg.state_qos)
            if not cfg.retain_will:
                client.publish(availability, b"", qos=cfg.state_qos, retain=True)
            client.publish(availability, "online", qos=cfg.state_qos, retain=cfg.retain_will)
            self.birth = bool(self.sent)
            self.refresh.set()
            async with asyncio.TaskGroup() as group:
                snapshots = group.create_task(self._snapshots(client))
                events = group.create_task(self._events(client, queue))
                while True:
                    signal = await signals.get()
                    if signal == "birth":
                        self.birth = True
                        self.refresh.set()
                    elif signal == "denied":
                        self.details.subscription_denied = True
                    else:
                        snapshots.cancel()
                        events.cancel()
                        return signal
        finally:
            try:
                if client.is_connected():
                    await self._retire(client)
            finally:
                client.disconnect()
                await asyncio.to_thread(client.loop_stop)

    async def _retire(self, client: mqtt.Client) -> None:
        cfg, new = self.cfg, self.replacement
        if new:
            for topic in self.sent:
                discovery = topic.endswith("/config")
                if (discovery and (not new.discovery or new.hass_id != cfg.hass_id)) or (
                    not discovery and new.topic != cfg.topic
                ):
                    client.publish(topic, b"", qos=cfg.state_qos, retain=True)
        info = client.publish(
            cfg.topic + "/availability", "offline", qos=cfg.state_qos, retain=cfg.retain_will
        )
        with contextlib.suppress(ValueError, RuntimeError):
            await asyncio.to_thread(info.wait_for_publish, 1)

    async def _events(self, client: mqtt.Client, queue: "asyncio.Queue[Event]") -> None:
        while True:
            event = await queue.get()
            client.publish(
                self.cfg.topic + "/events", event.model_dump_json(), qos=self.cfg.qos or 0
            )
            if event.box or event.kind.startswith(("box.", "tag.", "media.")):
                self.refresh.set()

    async def _snapshots(self, client: mqtt.Client) -> None:
        cfg = self.cfg
        while True:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.refresh.wait(), 10)
            self.refresh.clear()
            birth, self.birth = self.birth, False
            messages = await self._messages()
            for topic in self.sent.keys() - messages.keys():
                info = client.publish(topic, b"", qos=cfg.state_qos, retain=True)
                if info.rc == mqtt.MQTT_ERR_SUCCESS:
                    del self.sent[topic]
            for topic, payload in messages.items():
                if birth or self.sent.get(topic) != payload:
                    info = client.publish(topic, payload, qos=cfg.state_qos, retain=True)
                    if info.rc == mqtt.MQTT_ERR_SUCCESS:
                        self.sent[topic] = payload
                    else:
                        self.refresh.set()
            if not cfg.retain_will and cfg.discovery:
                client.publish(
                    cfg.topic + "/availability", "online", qos=cfg.state_qos, retain=cfg.retain_will
                )
            await asyncio.sleep(0.1)

    async def _messages(self) -> dict[str, str]:
        cfg = self.cfg
        identity = self.details.discovery_id
        availability = cfg.topic + "/availability"
        messages: dict[str, str] = {}
        if cfg.discovery:
            messages[f"homeassistant/binary_sensor/{identity}/connection/config"] = json.dumps(
                {
                    "name": "Connection",
                    "unique_id": f"{identity}_connection",
                    "device": {"identifiers": [identity], "name": cfg.hass_name},
                    "state_topic": availability,
                    "device_class": "connectivity",
                    "payload_on": "online",
                    "payload_off": "offline",
                    "qos": cfg.state_qos,
                }
            )
        for box in await self.service.boxes.list(self.service):
            if not re.fullmatch(r"[a-zA-Z0-9_-]+", box.id):
                continue
            state = f"{cfg.topic}/boxes/{box.id}/state"
            media = await self.service.resolve(box.ruid) if box.ruid else None
            values = box.model_dump() | {"title": media.title if media else None}
            messages[state] = json.dumps(values)
            if not cfg.discovery:
                continue
            uid = f"{identity}_{box.id}"
            for field, label in (
                ("online", "Online"),
                ("playback", "Playback"),
                ("title", "Title"),
                ("volume", "Volume"),
                ("charging", "Charging"),
            ):
                domain = "binary_sensor" if field in ("online", "charging") else "sensor"
                topic = f"homeassistant/{domain}/{uid}/{field}/config"
                expression = "value_json." + field
                if domain == "binary_sensor":
                    expression = (
                        f"('ON' if {expression} else 'OFF') if {expression} is not none else 'None'"
                    )
                messages[topic] = json.dumps(
                    {
                        "name": label,
                        "unique_id": f"{uid}_{field}",
                        "device": {
                            "identifiers": [uid],
                            "name": box.name or cfg.hass_name + " " + box.id[-6:],
                            "via_device": identity,
                        },
                        "state_topic": state,
                        "availability_topic": availability,
                        "value_template": "{{ " + expression + " }}",
                        "qos": cfg.state_qos,
                    }
                )
        return messages
