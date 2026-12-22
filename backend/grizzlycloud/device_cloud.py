"""Local operator policy and authenticated upstream transport for CC3200 services."""

import asyncio
import os
import re
import ssl
import tempfile
import tomllib
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import httpx
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from fastapi import Request, Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.responses import StreamingResponse
from starlette.types import Receive, Scope, Send

from . import device_firmware
from .service import Service, _Tag

_USER_AGENT = re.compile(r"TB/[0-9]{1,12} SP/[0-9]{1,12} HW/[0-9]{1,12}")
_SYSTEM_SLOT = re.compile(r"0000000[0-3]000000(?:0[0-9a-f]|1[0-8])")
_ZERO = "BD " + "0" * 64


class UpstreamError(Exception):
    """No usable response. Never include a URL, a token or certificate details."""


_ERRORS = (OSError, httpx.HTTPError, TimeoutError, UpstreamError)


class _Route(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, strict=True)
    box: str = Field(pattern=r"^Box-[a-f0-9]{12}$")
    origin: str = Field(pattern=r"^https://[a-zA-Z0-9.-]+(:[0-9]{1,5})?$")
    ruids: list[Annotated[str, Field(pattern=r"^[a-f0-9]{16}$")]] = Field(default_factory=list)
    cert: str
    key: str
    trust: str
    enabled: bool = True
    start_disabled: bool = False
    stream_content: bool = False
    progressive_cache: bool = False
    all_tags: bool = False
    time: bool = False
    content_v1: bool = False
    content_v2: bool = False
    v3_freshness: bool = False
    v3_setup: bool = False
    v3_meta: bool = False
    v3_chapter: bool = False
    v3_ota: bool = False
    claim: bool = False
    freshness: bool = False
    check_updates: bool = False
    log: bool = False
    ota_check: bool = False
    ota_delivery: bool = False
    ota_images: list[device_firmware.Image] | None = Field(
        default=None, min_length=1, max_length=32
    )
    cloud_reset: bool = False
    cache_seconds: int = Field(default=86400, ge=1, le=604800)

    def limits(self) -> dict[str, bool]:
        values = self.model_dump(
            exclude={
                "box",
                "origin",
                "ruids",
                "cert",
                "key",
                "trust",
                "cache_seconds",
                "check_updates",
                "start_disabled",
                "stream_content",
                "progressive_cache",
                "ota_images",
            }
        )
        if self.stream_content and self.progressive_cache:
            raise ValueError("Choose either progressive caching or direct streaming")
        if self.ruids and "content_v2" not in self.model_fields_set:
            values["content_v2"] = True  # Legacy explicit V2 route.
        if "freshness" not in self.model_fields_set:
            values["freshness"] = self.check_updates
        if values["ota_delivery"] and not values["ota_check"]:
            raise ValueError("OTA delivery requires explicit OTA checks")
        if self.ota_images:
            pairs = {(image.slot, image.current) for image in self.ota_images}
            if len(pairs) != len(self.ota_images):
                raise ValueError("Duplicate OTA slot and current version")
        return values


class _Config(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, strict=True)
    route: list[_Route] = Field(min_length=1)


@dataclass
class Source:
    origin: str
    context: ssl.SSLContext
    fingerprint: str
    permitted: set[str]
    lifetime: int
    stream_content: bool
    progressive_cache: bool = False
    # A null tag password can indicate an alternative tag. Never store the password.
    private: set[str] = field(default_factory=set)
    ota_images: tuple[device_firmware.Image, ...] = ()

    def allows(self, ruid: str, all_tags: bool, auth: str | None = None) -> bool:
        if auth == _ZERO:
            self.private.add(ruid)
        if ruid in self.private:
            return False
        return ruid in self.permitted or (all_tags and ruid.endswith("0304e0"))


def _context(route: _Route, base: Path) -> tuple[ssl.SSLContext, str]:
    cert, key, trust = (base / name for name in (route.cert, route.key, route.trust))
    data = cert.read_bytes()
    pem = data.lstrip().startswith(b"-----BEGIN")
    leaf = x509.load_pem_x509_certificate(data) if pem else x509.load_der_x509_certificate(data)
    if not leaf.not_valid_before_utc <= datetime.now(UTC) <= leaf.not_valid_after_utc:
        raise ValueError("Client certificate is not currently valid")
    identity = leaf.fingerprint(hashes.SHA256()).hex()
    if route.box != "Box-" + identity[:12]:
        raise ValueError("Upstream client certificate does not match configured box")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ca = trust.read_bytes()
    context.load_verify_locations(
        cadata=ca.decode("ascii") if ca.lstrip().startswith(b"-----BEGIN") else ca
    )
    with tempfile.TemporaryDirectory(prefix="grizzlycloud-client-") as work:
        if not pem:
            cert = Path(work) / "client.pem"
            cert.write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
        raw = key.read_bytes()
        if not raw.lstrip().startswith(b"-----BEGIN"):
            material = serialization.load_der_private_key(raw, password=None)
            key = Path(work) / "client.key"
            key.write_bytes(
                material.private_bytes(
                    serialization.Encoding.PEM,
                    serialization.PrivateFormat.PKCS8,
                    serialization.NoEncryption(),
                )
            )
        context.load_cert_chain(cert, key, password=b"")
    return context, identity


def request_headers(request: Request) -> dict[str, str]:
    # Preserve only firmware metadata, never cookies, arbitrary headers or proxy credentials.
    headers = {"Accept-Encoding": "identity"}
    ua = request.headers.get("user-agent", "")
    if _USER_AGENT.fullmatch(ua):
        headers["User-Agent"] = ua
    return headers


class Relay(StreamingResponse):
    """Own an already opened HTTP response until the downstream connection ends."""

    def __init__(
        self,
        stack: AsyncExitStack,
        reply: httpx.Response,
        length: int,
        headers: dict[str, str],
        *,
        payload: AsyncIterator[bytes] | None = None,
    ) -> None:
        self.stack = stack

        async def chunks() -> AsyncIterator[bytes]:
            sent = 0
            async for data in reply.aiter_raw(64 * 1024):
                sent += len(data)
                if sent > length:
                    raise UpstreamError
                yield data
            if sent != length:
                raise UpstreamError

        super().__init__(
            payload if payload is not None else chunks(),
            status_code=reply.status_code,
            media_type="application/octet-stream",
            headers={"Content-Length": str(length), **headers},
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            await self.stack.aclose()


class Cloud:
    def __init__(self) -> None:
        self.sources: dict[str, Source] = {}
        self.capacity = asyncio.Semaphore(2)
        self._firmware_lock = asyncio.Lock()

    def configure(
        self, service: Service, *, preview: bool = False, config_file: Path | None = None
    ) -> None:
        """A preview validates policy only. It never opens operator credentials."""
        self.monitor = service.monitor
        sources: dict[str, Source] = {}
        defaults: dict[str, dict[str, bool]] = {}
        limits: dict[str, dict[str, bool]] = {}
        tags: dict[str, set[str]] = {}
        streaming: dict[str, bool] = {}
        config = config_file or os.environ.get("GRIZZLYCLOUD_UPSTREAM_CONFIG")
        if config:
            path = Path(config).resolve(strict=True)
            with path.open("rb") as source:
                settings = _Config.model_validate(tomllib.load(source))
            credentials: dict[str, tuple[object, ...]] = {}
            for route in settings.route:
                origin = httpx.URL(route.origin)
                if not origin.host or origin.port == 0:
                    raise ValueError("Invalid upstream origin")
                box = route.box
                tags.setdefault(box, set()).update(route.ruids)
                streaming[box] = route.stream_content
                signature = (
                    route.origin,
                    route.cert,
                    route.key,
                    route.trust,
                    route.cache_seconds,
                    route.start_disabled,
                    route.stream_content,
                    route.progressive_cache,
                    tuple(route.ota_images or []),
                )
                flags = route.limits()
                if box in credentials:
                    if signature != credentials[box] or limits[box] != flags:
                        raise ValueError("A box requires a single consistent upstream policy")
                    if not preview:
                        sources[box].permitted.update(route.ruids)
                    continue
                if not preview:
                    context, identity = _context(route, path.parent)
                    sources[box] = Source(
                        route.origin,
                        context,
                        identity,
                        set(route.ruids),
                        route.cache_seconds,
                        route.stream_content,
                        progressive_cache=route.progressive_cache,
                        private=service.boxes.private_tags.setdefault(box, set()),
                        ota_images=tuple(route.ota_images or []),
                    )
                credentials[box] = signature
                limits[box] = flags
                defaults[box] = {
                    **flags,
                    "enabled": flags["enabled"] and not route.start_disabled,
                    "ota_delivery": False,
                    "cloud_reset": False,
                }
        self.sources = sources
        service.boxes.cloud_scope = {
            box: (len(values), streaming[box]) for box, values in tags.items()
        }
        service.boxes.cloud_limits = limits
        service.boxes.cloud_defaults = defaults
        service.boxes.diagnostics.cloud_enabled = any(
            service.boxes.cloud_policy(box).get("enabled") for box in self.sources
        )

    def route(self, service: Service, request: Request, feature: str) -> Source | None:
        box = request.state.box_id
        source = self.sources.get(box)
        if (
            not source
            or not service.boxes.allowed(box)
            or source.fingerprint != getattr(request.state, "device_key", "")
            or not service.boxes.cloud_policy(box).get(feature)
        ):
            if (
                source
                and feature != "ota_delivery"
                and not getattr(request.state, "denial_counted", False)
            ):
                request.state.denial_counted = True
                service.monitor.denied += 1
            return None
        return source

    async def protect_tag(self, service: Service, request: Request, ruid: str) -> None:
        """Observe an authenticated all-zero header even on a local hit or disabled route."""
        if request.headers.get("authorization") != _ZERO:
            return
        box = request.state.box_id
        identity = getattr(request.state, "device_key", "")
        source = self.sources.get(box)
        if (
            re.fullmatch(r"[a-f0-9]{64}", identity)
            and box == "Box-" + identity[:12]
            and (source is None or identity == source.fingerprint)
            and service.boxes.allowed(box)
        ):
            await service.boxes.protect_tag(box, ruid)

    async def title(
        self, service: Service, request: Request, feature: str, ruid: str
    ) -> Source | None:
        source = self.route(service, request, feature)
        if not source:
            return None
        async with service._sessions() as session:
            tag = await session.get(_Tag, ruid)
        if self.route(service, request, feature) is not source:
            return None
        policy = service.boxes.cloud_policy(request.state.box_id)
        if feature == "content_v1":
            if ruid in source.private or not _SYSTEM_SLOT.fullmatch(ruid):
                return None
        elif not source.allows(ruid, policy["all_tags"], request.headers.get("authorization")):
            service.monitor.denied += 1
            return None
        if tag and (tag.media_id is not None or tag.nocloud):
            service.monitor.denied += 1
            return None
        return source

    def client(self, source: Source, timeout: float = 2) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            verify=source.context,
            trust_env=False,
            follow_redirects=False,
            timeout=timeout,
            event_hooks={"request": [self.monitor.sending], "response": [self.monitor.received]},
        )

    async def exchange(
        self,
        service: Service,
        request: Request,
        feature: str,
        *,
        data: bytes | None = None,
        ruid: str | None = None,
    ) -> bytes | None:
        source = (
            await self.title(service, request, feature, ruid)
            if ruid
            else self.route(service, request, feature)
        )
        if not source:
            return None
        paths = {
            "claim": f"/v1/claim/{ruid}",
            "time": "/v1/time",
            "log": "/v1/log",
            "cloud_reset": "/v1/cloud-reset",
        }
        path = paths[feature]
        headers = request_headers(request)
        if feature == "claim":
            headers["Authorization"] = request.headers["authorization"]
        if feature == "log":
            headers["Content-Type"] = "application/octet-stream"
        try:
            async with (
                asyncio.timeout(1.75),
                self.client(source) as client,
                client.stream(
                    "POST" if data is not None else "GET",
                    source.origin + path,
                    headers=headers,
                    content=data,
                ) as reply,
            ):
                if reply.status_code not in (200, 204):
                    raise UpstreamError
                if feature == "time":
                    body = bytearray()
                    async for chunk in reply.aiter_raw(32):
                        body.extend(chunk)
                        if len(body) > 32:
                            raise UpstreamError
                    if not re.fullmatch(rb"[0-9]{10}", body.strip()):
                        raise UpstreamError
                    return bytes(body.strip())
                return b""
        except _ERRORS:
            await service.record(
                "cloud.failed", box=request.state.box_id, ruid=ruid, detail=feature
            )
            return None

    async def _pinned_ota(
        self, service: Service, request: Request, source: Source, slot: str, current: int, url: str
    ) -> Response:
        """A configured allowlist replaces unrestricted OTA forwarding for this route."""
        unchanged = Response(status_code=304)
        image = next(
            (row for row in source.ota_images if row.slot == int(slot) and row.current == current),
            None,
        )

        def allowed() -> bool:
            return (
                self.route(service, request, "ota_check") is source
                and self.route(service, request, "ota_delivery") is source
            )

        if image is None or not allowed() or "range" in request.headers:
            return unchanged
        name = image.filename(source.fingerprint, source.origin)
        ttl = source.lifetime if image.source == "cache" else None
        async with self._firmware_lock, asyncio.timeout(30):
            if not allowed():
                return unchanged
            data = await asyncio.to_thread(
                device_firmware.load, service.data_dir, name, image.sha256, ttl
            )
            if data is None:
                if image.source != "cache" or not allowed():
                    return unchanged
                async with (
                    self.client(source, timeout=5) as client,
                    client.stream("GET", url, headers=request_headers(request)) as reply,
                ):
                    if reply.status_code == 304:
                        return unchanged
                    data = await device_firmware.receive(reply, image.sha256)
                if not allowed():
                    return unchanged
                await asyncio.to_thread(
                    device_firmware.store, service.data_dir, name, data, image.sha256
                )
            if not allowed():
                return unchanged
            await service.record("cloud.ota_requested", box=request.state.box_id, detail=slot)
            if not allowed():
                return unchanged
            return Response(
                data, media_type="application/octet-stream", headers={"Cache-Control": "no-store"}
            )

    async def ota(self, service: Service, request: Request, slot: str) -> Response:
        unchanged = Response(status_code=304)
        source = self.route(service, request, "ota_check")
        query = request.scope["query_string"]
        if (
            not source
            or slot not in {"2", "3", "4", "5", "6"}
            or not re.fullmatch(rb"cv=[0-9]{1,10}", query)
        ):
            return unchanged
        url = f"{source.origin}/v1/ota/{slot}?{query.decode('ascii')}"
        try:
            if source.ota_images:
                return await self._pinned_ota(service, request, source, slot, int(query[3:]), url)
            async with AsyncExitStack() as stack:
                client = await stack.enter_async_context(self.client(source, timeout=5))
                reply = await stack.enter_async_context(
                    client.stream("GET", url, headers=request_headers(request))
                )
                if reply.status_code == 304:
                    return unchanged
                if reply.status_code != 200:
                    raise UpstreamError
                if not self.route(service, request, "ota_delivery"):
                    await service.record(
                        "cloud.ota_available", box=request.state.box_id, detail=slot
                    )
                    return unchanged
                length = reply.headers.get("content-length", "")
                mime = reply.headers.get("content-type", "").split(";")[0].lower()
                if (
                    mime not in {"application/octet-stream", "binary/octet-stream"}
                    or reply.headers.get("content-encoding", "identity") != "identity"
                    or not re.fullmatch("[0-9]{1,8}", length)
                    or not 0 < int(length) <= 16 * 1024**2
                ):
                    raise UpstreamError
                await service.record("cloud.ota_requested", box=request.state.box_id, detail=slot)
                return Relay(stack.pop_all(), reply, int(length), {"Content-Type": mime})
        except _ERRORS:
            await service.record("cloud.failed", box=request.state.box_id, detail="ota_check")
            return unchanged
