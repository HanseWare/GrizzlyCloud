"""Process telemetry and authenticated administration. Never return traffic or credentials."""

import asyncio
import time
from collections import deque
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel

from . import accounts
from .human_log import EVENTS, HumanLog, LogSettings, LogStatus

if TYPE_CHECKING:
    from .service import Service


class Line(BaseModel):
    seq: int
    at: str
    box: str
    kind: str
    ruid: str | None
    detail: str | None


class Monitor:
    def __init__(self, data_dir: Path) -> None:
        self.human = HumanLog(data_dir)
        self.started = time.monotonic()
        self.requests = 0
        self.responses = 0
        self.failures = 0
        self.denied = 0
        self.last_http: str | None = None
        self.last_error: str | None = None
        self.sequence = 0
        self.lines: deque[Line] = deque(maxlen=1000)

    async def drain(self) -> None:
        await self.human.drain()

    def trace(self, box: str, kind: str, ruid: str | None, detail: str | None) -> None:
        if not self.human.settings.enabled or kind not in EVENTS:
            return
        if detail is not None and (
            kind not in {"volume.changed", "playback.audio_id"}
            or len(detail) > 11
            or not detail.isascii()
            or not detail.removeprefix("-").isdecimal()
        ):
            detail = None
        self.sequence += 1
        self.lines.appendleft(
            Line(
                seq=self.sequence,
                at=datetime.now(UTC).isoformat(),
                box=box,
                kind=kind,
                ruid=ruid,
                detail=detail,
            )
        )

        self.human.record(self.lines[0].at, kind, detail)

    async def sending(self, request: httpx.Request) -> None:
        self.requests += 1

    async def received(self, response: httpx.Response) -> None:
        self.responses += 1
        self.last_http = datetime.now(UTC).isoformat()

    def failure(self) -> None:
        self.failures += 1
        self.last_error = datetime.now(UTC).isoformat()


class Status(BaseModel):
    uptime: int
    requests: int
    responses: int
    failures: int
    denied: int
    last_http: str | None
    last_error: str | None
    state: Literal["disabled", "waiting", "reply", "failure"]


def install(app: FastAPI, service: "Service", access: accounts.Access, path: Path | None) -> None:
    monitor = service.monitor

    @app.get("/api/system/status", tags=["System"])
    async def status() -> Status:
        enabled = service.boxes.diagnostics.listening and any(
            service.boxes.allowed(identity) and service.boxes.cloud_policy(identity).get("enabled")
            for identity in service.boxes.cloud_limits
        )
        result = Status(
            uptime=int(time.monotonic() - monitor.started),
            requests=monitor.requests,
            responses=monitor.responses,
            denied=monitor.denied,
            failures=monitor.failures,
            last_http=monitor.last_http,
            last_error=monitor.last_error,
            state="disabled",
        )
        if enabled:
            result.state = "waiting"
            if monitor.last_http:
                result.state = "reply"
            if monitor.last_error and monitor.last_error > (monitor.last_http or ""):
                result.state = "failure"
        return result

    @app.get("/api/system/rtnl", tags=["System"])
    async def logs(after: int = 0) -> list[Line]:
        """Decoded RTNL events since startup, newest first. No raw payloads."""
        return [item for item in monitor.lines if item.seq > after]

    @app.get("/api/system/rtnl/settings", tags=["System"])
    async def logging_status(response: Response) -> LogStatus:
        response.headers["Cache-Control"] = "no-store"
        return await monitor.human.status()

    @app.put("/api/system/rtnl/settings", tags=["System"])
    async def logging_settings(settings: LogSettings) -> LogStatus:
        try:
            await monitor.human.update(settings)
        except OSError:
            raise HTTPException(503, "Cannot save logging settings") from None
        if not settings.enabled:
            monitor.lines.clear()
        return await monitor.human.status()

    @app.get("/api/system/rtnl/file", tags=["System"], response_class=Response)
    async def download() -> Response:
        try:
            data = await monitor.human.download()
        except OSError:
            raise HTTPException(503, "Cannot read log") from None
        return Response(
            data,
            media_type="text/plain",
            headers={
                "Cache-Control": "no-store",
                "Content-Disposition": 'attachment; filename="rtnl.log"',
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.get("/api/auth/users", tags=["Accounts"])
    async def names(request: Request, response: Response) -> list[str]:
        response.headers["Cache-Control"] = "no-store"
        return sorted(access.accounts) if access.user(request) else []

    @app.post("/api/auth/users/{name}", tags=["Accounts"], status_code=204)
    async def modify(name: str, request: Request) -> Response:
        """Reauthenticate an administrator to add, change or remove an account."""
        actor = access.user(request)
        if path is None or not actor:
            raise HTTPException(403, "Web login must be enabled offline first")
        if not accounts.NAME.fullmatch(name):
            raise HTTPException(400, "Invalid name")
        if request.headers.get("content-type", "").split(";")[0] != "application/json":
            raise HTTPException(415)
        try:
            body = await request.json()
        except ValueError:
            raise HTTPException(400) from None
        if not isinstance(body, dict) or not isinstance(body.get("current"), str):
            raise HTTPException(400)
        action = body.get("action")
        password = body.get("password")
        if action not in ("add", "change", "remove") or (
            action != "remove" and (not isinstance(password, str) or not 15 <= len(password) <= 256)
        ):
            raise HTTPException(400)
        async with access.lock:
            if access.user(request) != actor:
                raise HTTPException(403)
            now = time.monotonic()
            while access.recent and access.recent[0] < now - 60:
                access.recent.popleft()
            if len(access.recent) >= 10:
                raise HTTPException(429)
            access.recent.append(now)
            if not await asyncio.to_thread(access._check, actor, body["current"]):
                raise HTTPException(403)
            if (action == "add") == (name in access.accounts) or (
                action == "remove" and name == actor
            ):
                raise HTTPException(409)
            try:
                if accounts._load(path) != access.accounts:
                    raise HTTPException(409, "Reload external changes first")
                await asyncio.to_thread(
                    accounts.edit, path, name, None if action == "remove" else password
                )
                access.accounts = accounts._load(path)
            except (OSError, ValueError):
                raise HTTPException(409, "Cannot update administrator file") from None
            for key, session in list(access.sessions.items()):
                if session[0] == name and key != request.cookies.get(accounts.COOKIE):
                    access.sessions.pop(key, None)
        return Response(status_code=204)
