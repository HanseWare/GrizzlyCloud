"""Opt-in event delivery. All networking is independent of device request handling."""

import asyncio
import contextlib
import hmac
import os
import secrets
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .mqtt_client import Broker, BrokerStatus, Publisher

if TYPE_CHECKING:
    from .service import Event, Service


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Hook(_Strict):
    enabled: bool = False
    url: str = Field(default="", max_length=2048)
    secret: str | None = Field(default=None, max_length=1024, repr=False)

    @model_validator(mode="after")
    def check(self) -> "Hook":
        if self.url or self.enabled:
            url = httpx.URL(self.url)
            if (
                url.scheme not in {"http", "https"}
                or not url.host
                or url.userinfo
                or url.fragment
                or url.query
                or url.port == 0
            ):
                raise ValueError("Use HTTP(S) without credentials, query or fragment")
        return self


class Settings(_Strict):
    mqtt: Broker
    webhook: Hook


class Stored(Settings):
    instance: str = Field(default_factory=lambda: secrets.token_hex(8), pattern=r"^[0-9a-f]{16}$")


class BrokerView(Broker):
    password: None = Field(default=None, exclude=True)
    password_set: bool


class HookView(Hook):
    secret: None = Field(default=None, exclude=True)
    secret_set: bool


class View(BaseModel):
    mqtt: BrokerView
    webhook: HookView
    status: dict[str, str]
    mqtt_status: BrokerStatus


def _save(path: Path, settings: Stored) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(settings.model_dump_json().encode())
            handle.flush()
            os.fsync(handle.fileno())
        except BaseException:
            handle.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


class Integrations:
    def __init__(self, service: "Service") -> None:
        self.service = service
        self.path = service.data_dir / "integrations.json"
        self.config = Stored(mqtt=Broker(), webhook=Hook())
        self.status = {"mqtt": "disabled", "webhook": "disabled"}
        self._lock = asyncio.Lock()
        self._workers = contextlib.AsyncExitStack()
        self.publisher = Publisher(service, self.config.mqtt, self.config.instance, self.status)
        self._tasks: list[asyncio.Task[None]] = []

    def view(self) -> View:
        broker, hook = self.config.mqtt, self.config.webhook
        return View(
            mqtt=BrokerView(
                **broker.model_dump(exclude={"password"}), password_set=bool(broker.password)
            ),
            webhook=HookView(**hook.model_dump(exclude={"secret"}), secret_set=bool(hook.secret)),
            status=self.status,
            mqtt_status=self.publisher.details,
        )

    async def start(self) -> None:
        if self.path.is_file():
            try:
                self.config = Stored.model_validate_json(self.path.read_bytes())
            except (OSError, ValueError, httpx.InvalidURL):
                self.status = dict.fromkeys(self.status, "error")
                return
        await self._launch()

    async def update(self, incoming: Settings) -> View:
        async with self._lock:
            m, w = incoming.mqtt, incoming.webhook
            prev = self.config.mqtt
            if m.password is None and prev.password:
                if m.endpoint != prev.endpoint:
                    raise HTTPException(422, "Re-enter or clear credentials for a new broker")
                m.password = prev.password
            if w.secret is None:
                w.secret = self.config.webhook.secret
            if m.tls_ca_file and m.enabled:
                try:
                    await asyncio.to_thread(m.context, self.service.data_dir)
                except (OSError, ValueError, RuntimeError):
                    raise HTTPException(422, "Invalid broker CA file") from None
            updated = Stored(mqtt=m, webhook=w, instance=self.config.instance)
            await asyncio.to_thread(_save, self.path, updated)
            self.publisher.replacement = m
            await self.close()
            self.config = updated
            await self._launch()
            return self.view()

    async def _launch(self) -> None:
        self.status = dict.fromkeys(self.status, "disabled")
        self.publisher = Publisher(
            self.service, self.config.mqtt, self.config.instance, self.status
        )
        for key, enabled, worker in [
            ("mqtt", self.config.mqtt.enabled, self.publisher.run),
            ("webhook", self.config.webhook.enabled, self._send),
        ]:
            if enabled:
                self.status[key] = "connecting" if key == "mqtt" else "ready"
                queue = await self._workers.enter_async_context(self.service.subscribe())
                self._tasks.append(asyncio.create_task(worker(queue)))

    async def close(self) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()
        await self._workers.aclose()

    async def _send(self, queue: "asyncio.Queue[Event]") -> None:
        hook = self.config.webhook
        async with httpx.AsyncClient(timeout=5, trust_env=False, follow_redirects=False) as client:
            while True:
                data = (await queue.get()).model_dump_json().encode()
                headers = {"Content-Type": "application/json"}
                if hook.secret:
                    signature = hmac.digest(hook.secret.encode(), data, "sha256").hex()
                    headers["X-GrizzlyCloud-Signature"] = "sha256=" + signature
                try:
                    async with (
                        asyncio.timeout(6),
                        client.stream("POST", hook.url, headers=headers, content=data) as response,
                    ):
                        self.status["webhook"] = "sent" if response.is_success else "error"
                except (httpx.HTTPError, httpx.InvalidURL, TimeoutError, OSError):
                    self.status["webhook"] = "error"

    async def retry(self) -> None:
        async with self._lock:
            if not self.config.mqtt.enabled or self.status["mqtt"] != "error":
                raise HTTPException(409, "MQTT is not waiting for retry")
            self.publisher.resume.set()


def install(app: FastAPI, service: "Service") -> None:
    hub = service.integrations

    @app.get("/api/integrations")
    async def show() -> View:
        return hub.view()

    @app.put(
        "/api/integrations",
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {"application/json": {"schema": _schema()}},
            }
        },
    )
    async def change(request: Request) -> View:
        # Validate here so FastAPI never echoes credentials in a validation error.
        try:
            settings = Settings.model_validate_json(await request.body())
        except (ValueError, httpx.InvalidURL):
            raise HTTPException(422, "Invalid integration settings") from None
        return await hub.update(settings)

    @app.post("/api/integrations/mqtt/retry", status_code=202)
    async def retry() -> dict[str, bool]:
        await hub.retry()
        return {"queued": True}

    @app.post("/api/integrations/test", status_code=202)
    async def test_delivery() -> dict[str, bool]:
        if not (hub.config.mqtt.enabled or hub.config.webhook.enabled):
            raise HTTPException(409, "Enable at least one integration")
        await service.record("integrations.test")
        return {"queued": True}


def _schema() -> dict[str, Any]:
    schema = Settings.model_json_schema()
    nested = schema.pop("$defs")
    for field in ("mqtt", "webhook"):
        schema["properties"][field] = nested["Broker" if field == "mqtt" else "Hook"]
    return schema
