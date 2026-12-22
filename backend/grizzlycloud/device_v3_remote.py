"""Opt-in V3 upstream operations with bounded replies and per-box chapter grants."""

import asyncio
import json
import re
import time
from collections import OrderedDict
from contextlib import AsyncExitStack
from typing import Any
from urllib.parse import urlencode

import httpx
from fastapi import Request, Response
from sqlalchemy import or_, select
from starlette.responses import JSONResponse

from .device_cloud import Cloud, Relay, Source, UpstreamError, request_headers
from .service import Service, _Tag

_FAILURES = (ValueError, RecursionError, UpstreamError, OSError, httpx.HTTPError, TimeoutError)
_SAFE = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._-]{0,255}")


def headers(request: Request) -> dict[str, str]:
    result = request_headers(request)
    auth = request.headers.getlist("authorization")
    if len(auth) == 1 and re.fullmatch(r"BD [0-9a-fA-F]{64}", auth[0]):
        result["Authorization"] = auth[0]
    return result


class Remote:
    def __init__(self, service: Service, cloud: Cloud):
        self.service = service
        self.cloud = cloud
        self.grants: OrderedDict[tuple[str, str], tuple[str, float]] = OrderedDict()

    async def exchange(
        self, request: Request, source: Source, path: str, raw: bytes | None = None
    ) -> dict[str, Any]:
        fields = headers(request)
        if raw is not None:
            fields["Content-Type"] = "application/json"
            fields.pop("Authorization", None)
        async with (
            asyncio.timeout(5),
            self.cloud.client(source, 4) as client,
            client.stream(
                "GET" if raw is None else "POST", source.origin + path, headers=fields, content=raw
            ) as reply,
        ):
            if (
                reply.status_code not in (200, 204)
                or reply.headers.get("content-encoding", "identity") != "identity"
            ):
                raise UpstreamError
            body = bytearray()
            async for chunk in reply.aiter_raw(16384):
                body.extend(chunk)
                if len(body) > 1048576:
                    raise UpstreamError
            value = json.loads(body) if body else {}
            if not isinstance(value, dict):
                raise UpstreamError
            json.dumps(value, allow_nan=False, ensure_ascii=False).encode()
            return value

    async def failed(self, request: Request, feature: str) -> Response:
        await self.service.record("cloud.failed", box=request.state.box_id, detail=feature)
        return Response(status_code=502)

    async def freshness(self, request: Request, values: dict[str, int]) -> set[str]:
        src = self.cloud.route(self.service, request, "v3_freshness")
        if not src:
            return set()
        all_tags = self.service.boxes.cloud_policy(request.state.box_id)["all_tags"]
        async with self.service._sessions() as session:
            private = set(
                await session.scalars(
                    select(_Tag.ruid).where(or_(_Tag.media_id.is_not(None), _Tag.nocloud.is_(True)))
                )
            )
        outgoing = {
            k.upper(): v for k, v in values.items() if k not in private and src.allows(k, all_tags)
        }
        if not outgoing:
            return set()
        try:
            result = await self.exchange(
                request, src, "/v3/freshness-check", json.dumps({"content": outgoing}).encode()
            )
            items = result.get("items")
            if not isinstance(items, list):
                raise UpstreamError
            return {k.lower() for k in items if isinstance(k, str) and k.upper() in outgoing}
        except _FAILURES:
            await self.failed(request, "v3_freshness")
            return set()

    async def status(self, request: Request, raw: bytes) -> Response:
        setup = request.url.path.endswith("setup-status")
        feature = "v3_setup" if setup else "v3_ota"
        src = self.cloud.route(self.service, request, feature)
        if src:
            try:
                result = await self.exchange(
                    request, src, "/v3/setup-status" if setup else "/v3/check-ota", raw
                )
                return JSONResponse(result)
            except _FAILURES:
                return await self.failed(request, feature)
        return Response(b"" if setup else b"{}", media_type="application/json")

    async def metadata(self, request: Request, key: str) -> Response:
        src = await self.cloud.title(self.service, request, "v3_meta", key)
        if not src:
            return Response(status_code=404)
        try:
            result = await self.exchange(request, src, "/v3/content-meta/" + key)
            items = result.get("content")
            if not isinstance(items, list) or len(items) > 1024:
                raise UpstreamError
            names = []
            for item in items:
                name = item.get("name") if isinstance(item, dict) else None
                if (
                    not isinstance(name, str)
                    or not _SAFE.fullmatch(name)
                    or name.startswith(("grizzlycloud_", "teddycloud_"))
                ):
                    raise UpstreamError
                names.append(name)
            box = request.state.box_id
            for name in names:
                self.grants[box, name] = (key, time.monotonic() + 3600)
                self.grants.move_to_end((box, name))
                if len(self.grants) > 4096:
                    self.grants.popitem(last=False)
            return JSONResponse(result)
        except _FAILURES:
            return await self.failed(request, "v3_meta")

    async def chapter(self, request: Request, name: str) -> Response:
        box = request.state.box_id
        key, until = self.grants.get((box, name), ("", 0))
        if (
            not key
            or time.monotonic() >= until
            or not self.cloud.route(self.service, request, "v3_meta")
        ):
            return Response(status_code=404)
        src = await self.cloud.title(self.service, request, "v3_chapter", key)
        if not src:
            return Response(status_code=404)
        args = request.query_params.getlist("auth")
        if len(args) > 1 or (args and len(args[0]) > 4096):
            return Response(status_code=400)
        query = "?" + urlencode({"auth": args[0]}) if args else ""
        return await self.download(request, src, "/v3/chapter/" + name + query, "v3_chapter")

    async def firmware(self, request: Request, kind: str, digest: str) -> Response:
        src = self.cloud.route(self.service, request, "v3_ota")
        if not src or not self.cloud.route(self.service, request, "ota_delivery"):
            return Response(status_code=404)
        return await self.download(request, src, f"/v3/ota/{kind}/{digest}", "v3_ota")

    async def download(self, request: Request, source: Source, path: str, feature: str) -> Response:
        fields = headers(request)
        span = request.headers.get("range")
        if span:
            if not re.fullmatch(r"bytes=[0-9]{1,14}-[0-9]{0,14}", span):
                return Response(status_code=416)
            fields["Range"] = span
        async with AsyncExitStack() as stack:
            try:
                client = await stack.enter_async_context(self.cloud.client(source, 12))
                reply = await stack.enter_async_context(
                    client.stream("GET", source.origin + path, headers=fields)
                )
                if reply.status_code in (404, 416):
                    return Response(status_code=reply.status_code)
                length = int(reply.headers.get("content-length", "-1"))
                if (
                    not 0 < length <= 2**31
                    or reply.status_code not in (200, 206)
                    or reply.headers.get("content-encoding", "identity") != "identity"
                ):
                    raise UpstreamError
                extra = {}
                if reply.status_code == 206:
                    content_range = reply.headers.get("content-range", "")
                    match = re.fullmatch(r"bytes ([0-9]+)-([0-9]+)/([0-9]+)", content_range)
                    if not match or not span:
                        raise UpstreamError
                    first, last, total = map(int, match.groups())
                    start, end = span[6:].split("-")
                    if (
                        last >= total
                        or last - first + 1 != length
                        or first != int(start)
                        or (end and last > int(end))
                    ):
                        raise UpstreamError
                    extra["Content-Range"] = content_range
                return Relay(stack.pop_all(), reply, length, extra)
            except _FAILURES:
                return await self.failed(request, feature)
