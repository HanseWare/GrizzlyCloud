"""V3 JSON and chapter operations on the private device ASGI application."""

import asyncio
import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, Response
from sqlalchemy import and_, or_, select
from starlette.responses import JSONResponse, StreamingResponse

from . import figures, figures_store
from .device_cloud import Cloud
from .device_v3_remote import Remote
from .service import Media, Service
from .taf import BLOCK, _parse_header

_TAG = re.compile(r"[a-fA-F0-9]{16}")
_NAME = re.compile(r"(grizzlycloud|teddycloud)_([0-9]{2,4})_([a-fA-F0-9]{16})(?:_([0-9a-f]{24}))?")
_LIMIT = 128 * 1024


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError
    return value


async def _body(request: Request) -> bytes | None:
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > _LIMIT:
            return None
        data.extend(chunk)
    return bytes(data)


def inventory(raw: bytes) -> dict[str, int]:
    data = json.loads(raw, object_pairs_hook=_unique)
    if not isinstance(data, dict) or not isinstance(data.get("content"), dict):
        raise ValueError("Invalid inventory")  # noqa: TRY004
    result: dict[str, int] = {}
    for key, value in data["content"].items():
        if (
            not _TAG.fullmatch(key)
            or key.lower() in result
            or type(value) is not int
            or not 0 <= value <= 0xFFFFFFFF
        ):
            raise ValueError
        result[key.lower()] = value
    return result


@dataclass(frozen=True)
class Chapter:
    path: Path
    start: int
    end: int
    prefix: int

    @property
    def size(self) -> int:
        return self.prefix + self.end - self.start

    def chunks(self, first: int, last: int) -> Iterator[bytes]:
        # Map a range of the virtual Ogg file onto at most two physical spans.
        with self.path.open("rb") as stream:
            for offset, length in [(0, self.prefix), (self.start, self.end - self.start)]:
                if first >= length:
                    first -= length
                    last -= length
                    continue
                stream.seek(BLOCK + offset + first)
                left = min(last + 1, length) - first
                while left > 0:
                    part = stream.read(min(left, 65536))
                    if not part:
                        raise OSError("Truncated chapter")
                    yield part
                    left -= len(part)
                first, last = 0, last - length
                if last < 0:
                    return

    def serve(self, request: Request, version: int) -> Response:
        first, last, status = 0, self.size - 1, 200
        span = request.headers.get("range")
        if span is not None and request.headers.get("if-range", str(version)) == str(version):
            match = re.fullmatch(r"bytes=([0-9]{0,16})-([0-9]{0,16})", span)
            invalid = Response(status_code=416, headers={"Content-Range": f"bytes */{self.size}"})
            if not match or not any(match.groups()):
                return invalid
            start, end = match.groups()
            if start:
                first = int(start)
                if end:
                    last = min(last, int(end))
            else:
                first = max(0, self.size - int(end))
            if first > last:
                return invalid
            status = 206
        headers = {"Accept-Ranges": "bytes", "Content-Length": str(last - first + 1)}
        if status == 206:
            headers["Content-Range"] = f"bytes {first}-{last}/{self.size}"
        return StreamingResponse(
            self.chunks(first, last),
            status_code=status,
            headers=headers,
            media_type="application/octet-stream",
        )


def chapters(media: Media) -> list[Chapter]:
    with media.path.open("rb") as stream:
        header = _parse_header(stream.read(BLOCK))
        starts = [block * BLOCK for block in header.chapters] or [0]
        if (
            starts[0]
            or starts != sorted(set(starts))
            or header.length + BLOCK != media.size
            or header.id != media.audio_id
        ):
            raise ValueError
        # Determine OpusHead and OpusTags lengths using Ogg lacing, including padding.
        for marker in (b"OpusHead", b"OpusTags"):
            page = stream.read(27)
            if len(page) != 27 or page[:4] != b"OggS":
                raise ValueError
            segments = stream.read(page[26])
            if len(segments) != page[26] or not stream.read(sum(segments)).startswith(marker):
                raise ValueError
        prefix = stream.tell() - BLOCK
        if prefix >= (starts[1] if len(starts) > 1 else header.length):
            raise ValueError
        return [
            Chapter(media.path, start, end, prefix if start else 0)
            for start, end in zip(starts, [*starts[1:], header.length], strict=True)
        ]


async def sales_id(service: Service, ruid: str, media: Media) -> str:
    """Prefer explicit tag hints, then explicit media choices, then an exact catalog match."""
    links = figures_store.links
    async with service._db.connect() as conn:
        rows = await conn.execute(
            select(links).where(
                or_(
                    and_(links.c.kind == "tag", links.c.key == ruid),
                    and_(links.c.kind == "media", links.c.key == media.id),
                )
            )
        )
        mapping = {row.kind: row for row in rows}
    hint = mapping.get("tag", mapping.get("media"))
    if hint is not None and hint.model:
        return str(hint.model)
    index = await figures._index(service)
    if hint is not None:
        item = index.items.get(hint.figure_id)
        return item.public.model if item else ""

    def checksum() -> str:
        with media.path.open("rb") as stream:
            return bytes(_parse_header(stream.read(BLOCK)).digest).hex()

    match = index.match(media.audio_id, await asyncio.to_thread(checksum))
    return match.model if match else ""


def install(app: FastAPI, service: Service, cloud: Cloud) -> None:
    upstream = Remote(service, cloud)

    @app.post("/v3/freshness-check")
    async def freshness(request: Request) -> Response:
        raw = await _body(request)
        if raw is None:
            return Response(status_code=413, headers={"Connection": "close"})
        try:
            values = inventory(raw)
        except (ValueError, RecursionError):
            return Response(status_code=400)
        assigned = await service.audio_ids()
        live = await service.live_tags()
        marks = await upstream.freshness(request, values)
        items = [
            key.upper()
            for key, value in values.items()
            if (key in live or assigned[key] != value if key in assigned else key in marks)
        ]
        await service.record("freshness.checked", box=request.state.box_id, detail=str(len(items)))
        return JSONResponse({"items": items})

    @app.post("/v3/setup-status")
    @app.post("/v3/check-ota")
    async def status(request: Request) -> Response:
        raw = await _body(request)
        if raw is None:
            return Response(status_code=413, headers={"Connection": "close"})
        return await upstream.status(request, raw)

    @app.get("/v3/ota/{kind}/{digest}")
    async def ota(request: Request, kind: str, digest: str) -> Response:
        if not re.fullmatch(r"[0-9]{1,9}", kind) or not re.fullmatch(r"[a-fA-F0-9]{1,128}", digest):
            return Response(status_code=404)
        return await upstream.firmware(request, kind, digest)

    @app.get("/v3/content-meta/{ruid}")
    async def metadata(request: Request, ruid: str) -> Response:
        if not _TAG.fullmatch(ruid):
            return Response(status_code=404)
        key = ruid.lower()
        await service.observe(key)
        media = await service.resolve(key)
        if not media:
            return await upstream.metadata(request, key)
        try:
            parts = await asyncio.to_thread(chapters, media)
            model = await sales_id(service, key, media)
        except (OSError, ValueError):
            return Response(status_code=409)
        live = key in await service.live_tags()
        return JSONResponse(
            {
                "version": media.audio_id,
                "contentType": "content_tonie",
                "tonieType": "content",
                "resumeBehavior": "alwaysReset" if live else "resume",
                "tonieSalesId": model,
                "content": [
                    {
                        "type": "audio",
                        "name": f"grizzlycloud_{i:02}_{key}_{media.id[:24]}",
                        "auth": "",
                        "analytics": {},
                        "fileSize": part.size,
                    }
                    for i, part in enumerate(parts)
                ],
            }
        )

    @app.get("/v3/chapter/{name}")
    async def chapter(request: Request, name: str) -> Response:
        match = _NAME.fullmatch(name)
        if not match:
            return await upstream.chapter(request, name)
        source, num, ruid, revision = match.groups()
        key = ruid.lower()
        media = await service.resolve(key)
        if (
            not media
            or (source == "grizzlycloud" and not revision)
            or (revision and revision != media.id[:24])
        ):
            return Response(status_code=404)
        try:
            parts = await asyncio.to_thread(chapters, media)
        except (OSError, ValueError):
            return Response(status_code=409)
        if int(num) >= len(parts):
            return Response(status_code=404)
        result = parts[int(num)].serve(request, media.audio_id)
        if result.status_code in {200, 206}:
            await service.record(
                "content.requested", ruid=key, box=request.state.box_id, detail=media.title
            )
        return result
