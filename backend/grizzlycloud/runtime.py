"""Authenticated session renewal and graceful application lifecycle controls."""

import asyncio
import time
from collections.abc import Callable

from fastapi import FastAPI, HTTPException, Request, Response
from starlette.background import BackgroundTask

from . import accounts, device_setup, first_run, media_api
from .service import Service


def install(
    app: FastAPI, service: Service, access: accounts.Access, restart: Callable[[], None] | None
) -> None:
    app.state.restarting = False

    async def verify(request: Request) -> str:
        user = access.user(request)
        if not user or not access.accounts:
            raise HTTPException(403, "Web login required")
        if request.headers.get("content-type", "").split(";")[0] != "application/json":
            raise HTTPException(415)
        try:
            body = await request.json()
        except ValueError:
            raise HTTPException(400) from None
        if (
            not isinstance(body, dict)
            or not isinstance(body.get("current"), str)
            or len(body["current"]) > 256
        ):
            raise HTTPException(400)
        now = time.monotonic()
        while access.recent and access.recent[0] < now - 60:
            access.recent.popleft()
        if len(access.recent) >= 10:
            raise HTTPException(429)
        access.recent.append(now)
        if (
            not await asyncio.to_thread(access._check, user, body["current"])
            or access.user(request) != user
        ):
            raise HTTPException(403)
        return user

    first_run.install(app, service, access, verify)
    device_setup.install(app, service, access, verify)

    @app.post("/api/auth/refresh-token", status_code=204, tags=["Accounts"])
    async def renew(request: Request) -> Response:
        """Rotate this browser session after verifying the current administrator."""
        async with access.lock:
            actor = await verify(request)
            response = Response(status_code=204, headers={"Cache-Control": "no-store"})
            access.issue(request, actor, response)
            return response

    @app.get("/api/system/restart", tags=["Administration"])
    async def available(request: Request) -> dict[str, bool]:
        return {
            "available": bool(restart and access.user(request)),
            "restarting": app.state.restarting,
        }

    @app.post("/api/system/restart", status_code=202, tags=["Administration"])
    async def request_restart(request: Request) -> Response:
        """Restart this application with the same startup options. Never reboot the host."""
        if restart is None:
            raise HTTPException(403, "Application restart unavailable")
        async with access.lock:
            await verify(request)
            manager = media_api._active.get(id(service))
            if (
                app.state.restarting
                or service.cache_jobs
                or service._write.locked()
                or service._encoder.locked()
                or (manager and manager.active)
                or service.boxes.diagnostics.connections
            ):
                raise HTTPException(409, "Server busy")
            app.state.restarting = True

        async def shutdown() -> None:
            try:
                await service.record("server.restarting")
            finally:
                if restart is not None:
                    restart()

        return Response(status_code=202, background=BackgroundTask(shutdown))
