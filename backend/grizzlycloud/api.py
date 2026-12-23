"""Loopback administration API. Never expose this app on the device listener."""

import asyncio
import re
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import HTMLResponse, Response, StreamingResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from . import (
    accounts,
    admin_access,
    archive,
    box_api,
    certificates,
    figures,
    folders,
    integrations,
    integrity,
    library_api,
    media_api,
    operations,
    plugins,
    preferences,
    progress,
    runtime,
)
from .service import MediaInfo, Service, State, Tag, TagChange
from .taf import BLOCK, MAX_SIZE, InvalidTaf


class _AdminGuard:
    """Reject cross-site browser writes and oversized uploads before multipart parsing."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] not in {"GET", "HEAD", "OPTIONS"}:
            request = Request(scope)
            origin = request.headers.get("origin")
            site = request.headers.get("sec-fetch-site")
            if site == "cross-site" or (
                site != "same-origin"
                and origin
                and origin != f"{request.url.scheme}://{request.url.netloc}"
            ):
                await Response(status_code=403)(scope, receive, send)
                return
            path = request.url.path
            maximum = 0
            if path in {
                "/api/integrations",
                "/api/auth/refresh-token",
                "/api/system/restart",
                "/api/setup/authority",
            } or path.startswith("/api/auth/users/"):
                maximum = 8192
            elif path.startswith("/api/setup/device/"):
                maximum = 128 * 1024
            elif path == "/api/plugins":
                maximum = plugins.MAX_PACKAGE
            elif path == "/api/catalog/import":
                maximum = 32 * 1024**2
            elif path in {"/api/media", "/api/jobs/upload"}:
                maximum = MAX_SIZE
            elif path.endswith(("/cover", "/image")):
                maximum = 8 * 1024**2
            elif path in {"/api/restore", "/api/import/teddycloud"}:
                maximum = 4 * 1024**3
            if maximum and scope["method"] in {"POST", "PUT", "PATCH"}:
                size = request.headers.get("content-length", "")
                if not size.isascii() or not size.isdecimal():
                    await Response(status_code=411)(scope, receive, send)
                    return
                overhead = (
                    65536
                    if request.headers.get("content-type", "").startswith("multipart/form-data")
                    else 0
                )
                if len(size) > 10 or int(size) > maximum + overhead:
                    await Response(status_code=413)(scope, receive, send)
                    return
        await self.app(scope, receive, send)


def _audio_region(header: str | None, size: int) -> tuple[int, int]:
    """Return a single half-open range in the embedded Ogg representation."""
    if header is None:
        return 0, size
    match = re.fullmatch(r"bytes=([0-9]{0,20})-([0-9]{0,20})", header)
    if match:
        first, last = match.groups()
        if first:
            start = int(first)
            stop = min(size, int(last) + 1) if last else size
            if start < stop:
                return start, stop
        elif last and int(last):
            return max(0, size - int(last)), size
    raise HTTPException(416, headers={"Content-Range": f"bytes */{size}"})


def _read_audio(path: Path, start: int, stop: int) -> Iterator[bytes]:
    with path.open("rb") as source:
        source.seek(BLOCK + start)
        while start < stop:
            data = source.read(min(stop - start, 128 * 1024))
            if not data:
                raise OSError("Truncated local media")
            yield data
            start += len(data)


def create_app(
    service: Service,
    accounts_path: Path | None = None,
    *,
    restart: Callable[[], None] | None = None,
) -> FastAPI:
    app = FastAPI(title="GrizzlyCloud", version="0.1.0", docs_url=None, redoc_url=None)

    @app.get("/docs", include_in_schema=False)
    async def docs() -> HTMLResponse:
        return get_swagger_ui_html(
            openapi_url="/openapi.json",
            title="GrizzlyCloud API",
            swagger_js_url="/swagger/swagger-ui-bundle.js",
            swagger_css_url="/swagger/swagger-ui.css",
            swagger_favicon_url="/bear.svg",
            swagger_ui_parameters={
                "validatorUrl": None,
                "displayRequestDuration": True,
                "filter": True,
            },
        )

    access = accounts.install(app, accounts_path)
    app.add_middleware(_AdminGuard)
    admin_access.install(app, service.data_dir)
    archive.install(app, service)
    figures.install(app, service)
    from . import quick_assignment

    quick_assignment.install(app, service)
    folders.install(app, service)
    plugins.install(app, service)
    integrations.install(app, service)
    integrity.install(app, service)
    box_api.install(app, service)
    preferences.install(app, service)
    certificates.install(app, service)
    from . import tb2_https

    tb2_https.install(app, service)
    runtime.install(app, service, access, restart)
    operations.install(app, service, access, accounts_path)
    media_api.install(app, service)
    library_api.install(app, service)
    progress.install(app, service, access)
    from . import notifications

    notifications.install(app, service, access)

    @app.get("/api/state")
    async def state() -> State:
        snapshot = await service.state()
        await figures.display_titles(service, snapshot.media)
        return snapshot

    @app.post("/api/media", status_code=201)
    async def upload(
        file: Annotated[
            UploadFile, File(description="TAF, MP3, WAV, FLAC, M4A, Ogg or Opus, up to 512 MiB")
        ],
        title: Annotated[str | None, Form(max_length=180)] = None,
    ) -> MediaInfo:
        if file.size and file.size > MAX_SIZE:
            raise HTTPException(413, "Media exceeds 512 MiB")
        filename = Path((file.filename or "").replace("\\", "/"))
        fallback = filename.stem.strip()
        name = (title or "").strip() or fallback[:180] or "Untitled"
        try:
            return await service.add_media(file.file, name, filename.suffix.lower())
        except InvalidTaf as error:
            raise HTTPException(422, str(error)) from error

    @app.put("/api/tags/{ruid}")
    async def assign(ruid: str, change: TagChange) -> Tag:
        """Create or edit a tag. Omit media_id to preserve it, send null to unlink.

        Assigning new local audio to an E00403 figure requires nocloud=true.
        Unlinking retains the cloud block until nocloud=false is explicitly requested.
        """
        try:
            return await service.assign(ruid, change)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        except LookupError as error:
            raise HTTPException(404, str(error)) from error

    @app.get(
        "/api/media/{media_id}/audio",
        response_class=StreamingResponse,
        responses={200: {"content": {"audio/ogg": {}}}, 206: {"description": "Partial audio"}},
    )
    @app.head("/api/media/{media_id}/audio", include_in_schema=False)
    async def audio(media_id: str, request: Request) -> Response:
        item = await service.media(media_id)
        if not item or not item.path.is_file():
            raise HTTPException(404, "Audio not found")
        size = item.size - BLOCK
        region = request.headers.get("range")
        start, stop = _audio_region(region, size)
        headers = {
            "Accept-Ranges": "bytes",
            "Content-Length": str(stop - start),
            "Content-Type": "audio/ogg",
            "X-Content-Type-Options": "nosniff",
        }
        if region:
            headers["Content-Range"] = f"bytes {start}-{stop - 1}/{size}"
        status = 206 if region else 200
        if request.method == "HEAD":
            return Response(status_code=status, headers=headers)
        return StreamingResponse(
            _read_audio(item.path, start, stop), status_code=status, headers=headers
        )

    @app.get(
        "/api/events",
        response_class=StreamingResponse,
        responses={200: {"content": {"text/event-stream": {}}}},
    )
    async def events(request: Request) -> StreamingResponse:
        """Refresh /api/state on every message, including the initial ready event."""

        async def messages() -> AsyncIterator[str]:
            async with service.subscribe() as inbox:
                yield 'data: {"kind":"ready"}\n\n'
                while not app.state.restarting and (not access.accounts or access.user(request)):
                    try:
                        message = await asyncio.wait_for(inbox.get(), timeout=15)
                    except TimeoutError:
                        if access.accounts and not access.user(request):
                            break
                        yield ": keepalive\n\n"
                    else:
                        if access.accounts and not access.user(request):
                            break
                        yield f"id: {message.id}\ndata: {message.model_dump_json()}\n\n"

        return StreamingResponse(
            messages(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return app
