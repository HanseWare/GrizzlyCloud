"""Opt-in, outbound-only TB2 settings bridge for a separately managed MQTT 5 broker."""

import asyncio
import json
import logging
import os
import ssl
import stat
import threading
import time
import tomllib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import paho.mqtt.client as mqtt
from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.properties import Properties
from paho.mqtt.subscribeoptions import SubscribeOptions
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.exc import SQLAlchemyError

from .service import Service

logger = logging.getLogger(__name__)
MAX_REQUEST = 1024
MAX_REPLY = 4096
MAX_BINDINGS = 32
COOLDOWN = 5.0
TIMEOUT = 8.0


class _Private(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class Binding(_Private):
    box: str = Field(pattern=r"^Box-[a-f0-9]{12}$")
    topic_id: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_:-]{0,63}$", repr=False)

    @property
    def topic(self) -> str:
        return f"toniebox/{self.topic_id}/settings/"


class Config(_Private):
    host: str = Field(min_length=1, max_length=253, pattern=r"^[a-zA-Z0-9.:-]+$", repr=False)
    port: int = Field(default=8883, ge=1, le=65535)
    username: str = Field(min_length=1, max_length=256, repr=False)
    password: str = Field(min_length=1, max_length=1024, repr=False)
    ca_file: str | None = Field(default=None, max_length=1024, repr=False)
    bindings: list[Binding] = Field(min_length=1, max_length=MAX_BINDINGS, repr=False)

    @model_validator(mode="after")
    def check(self) -> "Config":
        if any(
            not value.strip() or not value.isprintable() for value in (self.username, self.password)
        ):
            raise ValueError("Invalid broker credentials")
        if self.ca_file is not None and not Path(self.ca_file).is_absolute():
            raise ValueError("Expected an absolute trust path")
        ids = {row.topic_id.casefold().replace(":", "").replace("-", "") for row in self.bindings}
        if len(ids) != len(self.bindings) or len({row.box for row in self.bindings}) != len(
            self.bindings
        ):
            raise ValueError("Duplicate speaker binding")
        for row in self.bindings:
            if row.box[4:] in ids or row.box.casefold().replace("-", "") in ids:
                raise ValueError("Use a separate speaker alias")
        return self


def _load(path: Path) -> tuple[Config, ssl.SSLContext]:
    try:
        if not path.is_absolute() or path.is_symlink() or not path.is_file():
            raise ValueError
        with path.open("rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or (os.name == "posix" and info.st_mode & 0o077):
                raise ValueError
            raw = source.read(65537)
        if len(raw) > 65536:
            raise ValueError
        cfg = Config.model_validate(tomllib.loads(raw.decode("utf-8-sig")))
        context = ssl.create_default_context(cafile=cfg.ca_file)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        return cfg, context
    except (OSError, ValueError, TypeError, RuntimeError, RecursionError):
        # Never pass file contents, topic identifiers or credential errors to the console.
        raise ValueError("Invalid private TB2 broker configuration or CA") from None


async def _settings(service: Service, box: str) -> bytes | None:
    from .tb2 import desired

    values = await desired(service, box)
    if not values:
        return None
    data = json.dumps(values, allow_nan=False, separators=(",", ":")).encode()
    return data if len(data) <= MAX_REPLY else None


class _Session:
    """One clean connection. Only Paho callbacks touch admission state on the network thread."""

    def __init__(self, service: Service, cfg: Config, context: ssl.SSLContext):
        self.service = service
        self.cfg = cfg
        self.loop = asyncio.get_running_loop()
        self.routes = {row.topic + "request": row for row in cfg.bindings}
        self.ready = threading.Event()
        self.slots = threading.BoundedSemaphore(MAX_BINDINGS)
        self.cooldown: dict[str, float] = {}
        self.started: asyncio.Queue[bool] = asyncio.Queue()
        self.queue: asyncio.Queue[tuple[Binding, float] | None] = asyncio.Queue()
        self.acks: asyncio.Queue[tuple[int, bool]] = asyncio.Queue()
        self.client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv5, reconnect_on_failure=False
        )
        self.client.tls_set_context(context)
        self.client.username_pw_set(cfg.username, cfg.password)
        self.client.connect_timeout = 5
        self.client.max_inflight_messages_set(1)
        self.client.max_queued_messages_set(1)
        self.client.on_connect = self._connected
        self.client.on_subscribe = self._subscribed
        self.client.on_disconnect = self._closed
        self.client.on_message = self._received
        self.client.on_publish = self._confirmed

    def _connected(
        self, client: mqtt.Client, _: Any, flags: Any, reason: Any, properties: Any
    ) -> None:
        if not reason.is_failure:
            # Preserve the RETAIN bit even on live messages and suppress retained replay.
            options = SubscribeOptions(qos=1, retainAsPublished=True, retainHandling=2)
            result, _mid = client.subscribe([(name, options) for name in self.routes])
            if result == mqtt.MQTT_ERR_SUCCESS:
                return
        self.loop.call_soon_threadsafe(self.started.put_nowait, False)

    def _subscribed(
        self, client: mqtt.Client, _: Any, mid: int, reasons: Any, properties: Any
    ) -> None:
        success = len(reasons) == len(self.routes) and not any(code.is_failure for code in reasons)
        if success:
            self.ready.set()
        self.loop.call_soon_threadsafe(self.started.put_nowait, success)

    def _closed(self, *_: Any) -> None:
        self.ready.clear()
        self.loop.call_soon_threadsafe(self.started.put_nowait, False)
        self.loop.call_soon_threadsafe(self.queue.put_nowait, None)
        self.loop.call_soon_threadsafe(self.acks.put_nowait, (0, False))

    def _received(self, client: mqtt.Client, _: Any, message: mqtt.MQTTMessage) -> None:
        if (
            not self.ready.is_set()
            or message.retain
            or message.dup
            or len(message.payload) > MAX_REQUEST
        ):
            return
        row = self.routes.get(message.topic)
        now = time.monotonic()
        if (
            row is None
            or now < self.cooldown.get(row.box, 0)
            or not self.slots.acquire(blocking=False)
        ):
            return
        self.cooldown[row.box] = now + COOLDOWN
        self.loop.call_soon_threadsafe(self.queue.put_nowait, (row, now))

    def _confirmed(
        self, client: mqtt.Client, _: Any, mid: int, reason: Any, properties: Any
    ) -> None:
        self.loop.call_soon_threadsafe(self.acks.put_nowait, (mid, not reason.is_failure))

    async def _reply(self, row: Binding, received: float) -> None:
        if time.monotonic() - received > TIMEOUT:
            return
        async with asyncio.timeout(TIMEOUT):
            data = await _settings(self.service, row.box)
            if data is None or not self.ready.is_set() or time.monotonic() - received > TIMEOUT:
                return
            options = Properties(PacketTypes.PUBLISH)
            options.MessageExpiryInterval = 10
            sent = self.client.publish(
                row.topic + "desired", data, qos=1, retain=False, properties=options
            )
            if sent.rc != mqtt.MQTT_ERR_SUCCESS:
                raise ConnectionError
            mid, ok = await self.acks.get()
            if mid != sent.mid or not ok:
                raise ConnectionError
        # A broker acknowledgement does not prove that the speaker applied settings.
        # Passing the alias as detail avoids creating a synthetic online heartbeat.
        await self.service.record("box.settings_published", detail=row.box)

    async def run(self) -> None:
        options = Properties(PacketTypes.CONNECT)
        options.MaximumPacketSize = 8192
        options.ReceiveMaximum = MAX_BINDINGS
        connecting = asyncio.create_task(
            asyncio.to_thread(
                self.client.connect,
                self.cfg.host,
                self.cfg.port,
                keepalive=30,
                clean_start=True,
                properties=options,
            )
        )
        try:
            try:
                await asyncio.shield(connecting)
            except asyncio.CancelledError:
                await asyncio.gather(connecting, return_exceptions=True)
                raise
            if self.client.loop_start() != mqtt.MQTT_ERR_SUCCESS:
                raise ConnectionError
            if not await asyncio.wait_for(self.started.get(), timeout=TIMEOUT):
                raise ConnectionError
            while self.ready.is_set():
                request = await self.queue.get()
                if request is None:
                    return
                try:
                    await self._reply(*request)
                finally:
                    self.slots.release()
        finally:
            self.ready.clear()
            await asyncio.to_thread(self.client.disconnect)
            await asyncio.to_thread(self.client.loop_stop)


async def _run(service: Service, cfg: Config, context: ssl.SSLContext) -> None:
    delay = 1
    while True:
        started = time.monotonic()
        try:
            await _Session(service, cfg, context).run()
        except (OSError, ValueError, RuntimeError, SQLAlchemyError, TypeError):
            logger.warning("TB2 settings bridge unavailable. Retrying.")
        if time.monotonic() - started > 60:
            delay = 1
        await asyncio.sleep(delay)
        delay = min(delay * 2, 60)


@asynccontextmanager
async def bridge(service: Service, path: Path) -> AsyncIterator[None]:
    cfg, context = await asyncio.to_thread(_load, path)
    task = asyncio.create_task(_run(service, cfg, context))
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
