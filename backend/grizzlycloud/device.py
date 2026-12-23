"""Private device API. Only serve behind the mutually authenticated listener."""

import re
import time
from collections.abc import Awaitable, Callable, Iterable
from pathlib import Path

from fastapi import FastAPI, Request, Response
from starlette.responses import FileResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from . import random_title, redownload
from .device_cache import available
from .device_cloud import Relay, UpstreamError
from .device_upstream import Upstream
from .service import Service
from .wire import BoxSettings, decode_rtnl, freshness

_RUID = re.compile(r"[0-9a-fA-F]{16}")
_BD = re.compile(r"BD [0-9a-fA-F]{64}", flags=re.ASCII)
_DEFAULT_SETTINGS = BoxSettings()
_MAX_POST = 128 * 1024
_RANGE_HEADERS = {b"range", b"if-range"}


def _authorized(request: Request) -> bool:
    values = request.headers.getlist("authorization")
    return len(values) == 1 and _BD.fullmatch(values[0]) is not None


def _wire_headers(headers: Iterable[tuple[bytes, bytes]], close: bool) -> list[tuple[bytes, bytes]]:
    """Shape headers like TeddyCloud: conventional capitalization and explicit keep-alive.

    ASGI servers emit lowercase names. That is valid HTTP, but embedded clients may compare
    names literally. File validators are omitted, the speaker resumes with its audio ID.
    """
    result = [
        (name.title(), value)
        for name, value in headers
        if name.lower() not in (b"etag", b"last-modified")
    ]
    if not close and not any(name == b"Connection" for name, _ in result):
        result.append((b"Connection", b"keep-alive"))
    return result


def _closing(status: int) -> Response:
    return Response(status_code=status, headers={"Connection": "close"})


class _DeviceAccess:
    """Check policy on every request, including requests on a reused connection."""

    def __init__(self, app: ASGIApp, service: Service) -> None:
        self.app, self.store = app, service.boxes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            asked = [v.lower() for k, v in scope["headers"] if k.lower() == b"connection"]
            close = scope["http_version"] != "1.1" or any(b"close" in v for v in asked)
            inner = send
            started = False

            async def shaped(message: Message) -> None:
                nonlocal started
                started = True
                if message["type"] == "http.response.start":
                    message = {**message, "headers": _wire_headers(message["headers"], close)}
                await inner(message)

            box = scope.get("state", {}).get("box_id")
            if not box or not self.store.allowed(box):
                self.store.diagnostics.blocked += 1
                await _closing(403)(scope, receive, shaped)
                return
            self.store.diagnostics.http_requests += 1
            try:
                await self.app(scope, receive, shaped)
            except Exception:
                # The framework's own error page would bypass the header shaping.
                if not started:
                    await _closing(500)(scope, receive, shaped)
                raise
            return
        await self.app(scope, receive, send)


class _AudioFile(FileResponse):
    """The speaker sends an unquoted decimal audio ID in If-Range."""

    def __init__(
        self,
        path: str,
        audio_id: int,
        service: Service,
        ruid: str,
        *,
        cache_allowed: Callable[[], Awaitable[bool]] | None = None,
        whole: bool = False,
    ) -> None:
        self.service = service
        self.whole = whole
        self.cache_allowed = cache_allowed
        self.cache_route = (
            service.boxes.cache.get(Path(path).name)
            if Path(path).parent == service.data_dir / "upstream-cache"
            else None
        )
        self.ruid = ruid
        super().__init__(path, media_type="application/octet-stream")
        self.audio_id = str(audio_id)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if self.whole:
            headers = [(k, v) for k, v in scope["headers"] if k.lower() not in _RANGE_HEADERS]
            scope = {**scope, "headers": headers}
        # Count bytes handed to ASGI. Playback requires separate RTNL evidence.
        status = 0
        total = 0

        async def counted(message: Message) -> None:
            nonlocal status, total
            await send(message)
            if message["type"] == "http.response.start":
                status = message["status"]
            elif message["type"] == "http.response.body":
                total += len(message.get("body", b""))

        if self.cache_allowed is not None:
            route = self.cache_route
            if not route or route.box != scope["state"]["box_id"] or route.ruid != self.ruid:
                await Response(status_code=404)(scope, receive, send)
                return
            async with route.lock:
                if not await self.cache_allowed() or not available(
                    self.service.data_dir, Path(self.path), route.lifetime
                ):
                    await Response(status_code=404)(scope, receive, send)
                    return
                await super().__call__(scope, receive, counted)
        else:
            await super().__call__(scope, receive, counted)
        if status in (200, 206) and total:
            await self.service.record(
                "content.response",
                ruid=self.ruid,
                box=scope["state"]["box_id"],
                detail=f"HTTP {status} · {total} B",
            )

    def _should_use_range(self, http_if_range: str) -> bool:
        return http_if_range == self.audio_id or super()._should_use_range(http_if_range)


async def _read(request: Request) -> bytes | None:
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > _MAX_POST:
            return None
        data.extend(chunk)
    return bytes(data)


async def record_rtnl(service: Service, box: str, payload: bytes) -> None:
    """Accept an RPC without its four-byte length. Malformed messages raise ValueError."""
    if not service.boxes.allowed(box):
        service.boxes.diagnostics.blocked += 1
        return
    events = decode_rtnl(payload)
    service.boxes.diagnostics.rtnl_frames += 1
    if service.boxes.heartbeat_due(box) and not events:
        await service.record("box.heartbeat", box=box)
    for event in events:
        if event.kind == "tag.valid" and event.ruid:
            await service.observe(event.ruid)
        if service.boxes.allowed(box):
            ruid = service.boxes.telemetry(box, event)
            service.monitor.trace(box, event.kind, ruid, event.detail)
            await service.record(event.kind, box=box, ruid=ruid, detail=event.detail)


def create_device_app(service: Service, settings: BoxSettings = _DEFAULT_SETTINGS) -> FastAPI:
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False)

    service.boxes.defaults = settings
    remote = Upstream.from_env(service)
    app.add_middleware(_DeviceAccess, service=service)
    from .device_v3 import install

    install(app, service, remote)

    @app.get("/v1/time")
    async def clock(request: Request) -> Response:
        service.boxes.boot(request.state.box_id)
        await service.record("box.seen", box=request.state.box_id)
        now = await remote.exchange(service, request, "time")
        return Response(now or str(int(time.time())), media_type="text/plain")

    @app.get("/v1/ota/{slot}")
    async def ota(request: Request, slot: str) -> Response:
        if not slot.isascii() or not slot.isdecimal():
            return Response(status_code=404)
        return await remote.ota(service, request, slot)

    @app.post("/v1/cloud-reset")
    async def reset(request: Request) -> Response:
        # Local acknowledgment by default. Do not retry a remote reset.
        body = await _read(request)
        if body is None:
            return _closing(413)
        if body or request.scope["query_string"]:
            return Response(status_code=400)
        if remote.route(service, request, "cloud_reset"):
            result = await remote.exchange(service, request, "cloud_reset", data=b"")
            if result is None:
                return Response(status_code=502)
            await service.record("cloud.reset_requested", box=request.state.box_id)
        return Response(b"{}", media_type="application/json")

    @app.post("/v1/log")
    async def log(request: Request) -> Response:
        body = await _read(request)
        if body is None:
            return _closing(413)
        await remote.exchange(service, request, "log", data=body)
        return Response(status_code=200)

    @app.post("/v1/freshness-check")
    async def check(request: Request) -> Response:
        body = await _read(request)
        if body is None:
            return _closing(413)
        try:
            box = request.state.box_id
            marks, upstream_reply = await remote.updates(service, request, body)
            # A local assignment can change while the upstream check is in flight.
            assignments = await service.audio_ids()
            sync = service.boxes.prepare_sync(box, upstream_reply)
            source = remote.sources.get(box)
            requested = await redownload.marks(
                service,
                box,
                assignments,
                authenticated_origin=source is not None
                and source.fingerprint == getattr(request.state, "device_key", ""),
            )
            data, count = freshness(
                body,
                assignments,
                sync.values,
                marks,
                await service.live_tags() | await service.random_tags(),
                requested,
            )
        except ValueError:
            return Response(status_code=400)
        await service.record("freshness.checked", box=request.state.box_id, detail=str(count))
        return service.boxes.sync_response(box, sync, data)

    @app.get("/v1/claim/{ruid}")
    async def claim(request: Request, ruid: str) -> Response:
        if not _RUID.fullmatch(ruid):
            return Response(status_code=404)
        if not _authorized(request):
            return Response(status_code=401)
        await remote.protect_tag(service, request, ruid.lower())
        await service.observe(ruid.lower())
        await remote.exchange(service, request, "claim", ruid=ruid.lower())
        await service.record("tag.claimed", ruid=ruid.lower(), box=request.state.box_id)
        return Response(status_code=204)

    async def content(request: Request, ruid: str, *, discover: bool) -> Response:
        if not _RUID.fullmatch(ruid):
            return Response(status_code=404)
        key = ruid.lower()
        if discover:
            await remote.protect_tag(service, request, key)
            await service.observe(key)
        media = await service.resolve(key)
        box = request.state.box_id
        ticket = (
            await redownload.pending(service, box, key, media.id if media else None)
            if discover
            else None
        )

        def deliver(response: Response) -> Response:
            return redownload.Delivery(service, ticket, response) if ticket else response

        if media is None and remote.sources:
            try:
                cached = await remote.resolve(
                    service, request, key, 2 if discover else 1, bypass=ticket is not None
                )
            except UpstreamError:
                await service.record("cloud.failed", ruid=key, box=box)
                return Response(status_code=502)
            if isinstance(cached, Relay):
                try:
                    await service.record("content.requested", ruid=key, box=box)
                except BaseException:
                    await cached.stack.aclose()
                    raise
                return deliver(cached)
            if not service.boxes.allowed(box):
                return _closing(403)
            if cached:
                if discover:
                    await service.identify(key, cached.audio_id, cached.checksum)
                await service.record("content.requested", ruid=key, box=box)

                async def allowed() -> bool:
                    feature = "content_v2" if discover else "content_v1"
                    return await remote.title(service, request, feature, key) is not None

                return deliver(
                    _AudioFile(
                        str(cached.path), cached.audio_id, service, key, cache_allowed=allowed
                    )
                )
        if media is None or not media.path.is_file():
            await service.record("content.missing", ruid=key, box=request.state.box_id)
            return Response(status_code=404)
        resumed = True
        if discover and key in await service.random_tags():
            media, resumed = await random_title.pick(
                service,
                box,
                key,
                media,
                request.headers.get("range", ""),
                request.headers.get("if-range", ""),
            )
        await service.record(
            "content.requested", ruid=key, box=request.state.box_id, detail=media.title
        )
        return deliver(_AudioFile(str(media.path), media.audio_id, service, key, whole=not resumed))

    @app.get("/v1/content/{ruid}")
    async def system_slot(request: Request, ruid: str) -> Response:
        return await content(request, ruid, discover=False)

    @app.get("/v2/content/{ruid}")
    async def assigned(request: Request, ruid: str) -> Response:
        # mTLS authenticates the client. Never persist tag credentials.
        if not _authorized(request):
            return Response(status_code=401)
        return await content(request, ruid, discover=True)

    return app
