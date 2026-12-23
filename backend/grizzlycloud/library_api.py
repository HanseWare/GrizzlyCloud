"""Library maintenance, figure artwork and local listening history."""

import asyncio
import hashlib
import re
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import FastAPI, File, HTTPException, Query, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select

from . import figures, media_api
from .media_catalog import MAX_COVER, normalize_image
from .progress import Progress
from .service import Event, MediaInfo, Service, Tag, _Event, _Media, _Play, _Tag
from .uid import UID


class Rename(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=180)


class Day(BaseModel):
    date: str
    plays: int


class Title(BaseModel):
    title: str
    plays: int


class Speaker(BaseModel):
    id: str
    plays: int


class Stats(BaseModel):
    plays: int
    minutes: int
    days: list[Day]
    titles: list[Title]
    boxes: list[Speaker]


def tag_key(ruid: str) -> str:
    try:
        return UID.from_ruid(ruid).ruid
    except ValueError as exc:
        raise HTTPException(422, "Expected 16 hexadecimal digits") from exc


async def _discard_orphan(service: Service, image_id: str | None) -> None:
    if not image_id:
        return
    async with service._write, service._sessions() as session:
        if not await session.scalar(select(_Tag.ruid).where(_Tag.image_id == image_id).limit(1)):
            (service._art / f"{image_id}.jpg").unlink(missing_ok=True)


def _write_image(path: Path, data: bytes) -> None:
    staging = path.with_suffix(f".{uuid4().hex}.part")
    try:
        staging.write_bytes(data)
        staging.replace(path)
    finally:
        staging.unlink(missing_ok=True)


async def _update_image(service: Service, ruid: str, data: bytes | None) -> Tag:
    key = tag_key(ruid)
    async with service._transaction() as (session, events):
        tag = await session.get(_Tag, key)
        if tag is None:
            raise HTTPException(404, "Tag not found")
        old = tag.image_id
        tag.image_id = hashlib.sha256(data).hexdigest() if data else None
        if data:
            await asyncio.to_thread(_write_image, service._art / f"{tag.image_id}.jpg", data)
        events.append(_Event(kind="tag.image", ruid=key))
        result = Tag.from_record(tag, service.boxes)
    if old != tag.image_id:
        await _discard_orphan(service, old)
    return result


async def statistics(service: Service, days: int) -> Stats:
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    start = today - timedelta(days=days - 1)
    daily = {(start + timedelta(days=n)).date().isoformat(): 0 for n in range(days)}
    titles: Counter[str] = Counter()
    boxes: Counter[str] = Counter()
    seconds = 0.0
    async with service._sessions() as session:
        rows = await session.stream_scalars(select(_Play).where(_Play.started >= start.isoformat()))
        async for play in rows:
            date = play.started[:10]
            if date not in daily:
                continue
            daily[date] += 1
            boxes[play.box] += 1
            if play.title:
                titles[play.title] += 1
            if play.ended:
                elapsed = datetime.fromisoformat(play.ended) - datetime.fromisoformat(play.started)
                if 0 < elapsed.total_seconds() <= 24 * 3600:
                    seconds += elapsed.total_seconds()
    return Stats(
        plays=sum(daily.values()),
        minutes=round(seconds / 60),
        days=[Day(date=k, plays=v) for k, v in daily.items()],
        titles=[Title(title=k, plays=v) for k, v in titles.most_common(10)],
        boxes=[Speaker(id=k, plays=v) for k, v in boxes.most_common()],
    )


def install(app: FastAPI, service: Service) -> None:
    @app.get("/api/media/{media_id}/download", tags=["Library"], response_class=FileResponse)
    async def download(media_id: str) -> FileResponse:
        """Download the original TAF including the complete speaker header."""
        item = await service.media(media_id)
        if not item:
            raise HTTPException(404, "Media not found")
        name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", item.title).strip(". ")[:120]
        return FileResponse(
            item.path, media_type="application/octet-stream", filename=f"{name or item.id}.taf"
        )

    @app.patch("/api/media/{media_id}", tags=["Library"])
    async def rename(media_id: str, change: Rename) -> MediaInfo:
        async with service._transaction() as (session, events):
            item = await session.get(_Media, media_id)
            if not item:
                raise HTTPException(404, "Media not found")
            item.title = change.title
            events.append(_Event(kind="media.renamed", detail=item.title, media_id=item.id))
            return MediaInfo.model_validate(item, from_attributes=True)

    @app.delete("/api/media/{media_id}", tags=["Library"], status_code=204)
    async def remove(media_id: str) -> Response:
        """Refuse removal while any tag is linked. Compiled playlists keep their own audio."""
        async with service._transaction() as (session, events):
            item = await session.get(_Media, media_id)
            if not item:
                raise HTTPException(404, "Media not found")
            if await session.scalar(select(_Tag.ruid).where(_Tag.media_id == media_id).limit(1)):
                raise HTTPException(409, "Unlink this title from its tags before deleting it")
            await session.execute(delete(Progress).where(Progress.media_id == media_id))
            await figures.unlink(session, "media", media_id)
            await session.delete(item)
            events.append(_Event(kind="media.deleted", detail=item.title, media_id=item.id))
        # A concurrent re-import of the same hash takes precedence over cleanup.
        async with service._write, service._sessions() as session:
            if await session.get(_Media, media_id) is None:
                await media_api.remove_details(service, media_id)
                (service._files / f"{media_id}.taf").unlink(missing_ok=True)
        return Response(status_code=204)

    @app.delete("/api/tags/{ruid}", tags=["Tags"], status_code=204)
    async def forget(ruid: str) -> Response:
        key = tag_key(ruid)
        async with service._transaction() as (session, events):
            tag = await session.get(_Tag, key)
            if not tag:
                raise HTTPException(404, "Tag not found")
            old = tag.image_id
            await figures.unlink(session, "tag", key)
            await figures.forget_observation(session, key)
            await session.delete(tag)
            events.append(_Event(kind="tag.deleted", ruid=key))
        await _discard_orphan(service, old)
        return Response(status_code=204)

    @app.post("/api/tags/{ruid}/image", tags=["Tags"])
    async def photo(ruid: str, file: Annotated[UploadFile, File()]) -> Tag:
        """Accept a still JPEG, PNG or WebP up to 8 MiB and 16 MP. Strip metadata."""
        raw = await file.read(MAX_COVER + 1)
        if len(raw) > MAX_COVER:
            raise HTTPException(413, "Image exceeds 8 MiB")
        try:
            data = await asyncio.to_thread(normalize_image, raw)
        except ValueError as exc:
            raise HTTPException(422, "Invalid image") from exc
        return await _update_image(service, ruid, data)

    @app.delete("/api/tags/{ruid}/image", tags=["Tags"])
    async def clear_photo(ruid: str) -> Tag:
        return await _update_image(service, ruid, None)

    @app.get("/api/tags/{ruid}/image", tags=["Tags"], response_class=FileResponse)
    async def read_photo(ruid: str) -> FileResponse:
        async with service._sessions() as session:
            tag = await session.get(_Tag, tag_key(ruid))
            if tag and tag.image_id:
                path = service._art / f"{tag.image_id}.jpg"
                if path.is_file() and not path.is_symlink():
                    return FileResponse(
                        path,
                        media_type="image/jpeg",
                        headers={"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"},
                    )
        raise HTTPException(404, "No image for this tag")

    @app.get("/api/history", tags=["Activity"])
    async def history(
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
        before: int | None = None,
        box: str | None = None,
        ruid: str | None = None,
        kind: str | None = None,
    ) -> list[Event]:
        """Newest first. Pass the last event id as before to request the next page."""
        stmt = select(_Event)
        if before is not None:
            if not 0 <= before < 2**63:
                raise HTTPException(422, "Invalid event cursor")
            stmt = stmt.where(_Event.id < before)
        if box:
            stmt = stmt.where(_Event.box == box)
        if ruid:
            stmt = stmt.where(_Event.ruid == tag_key(ruid))
        if kind:
            stmt = stmt.where(_Event.kind == kind)
        async with service._sessions() as session:
            result = await session.scalars(stmt.order_by(_Event.id.desc()).limit(limit))
            return [Event.model_validate(e, from_attributes=True) for e in result]

    @app.get("/api/stats", tags=["Activity"])
    async def stats(days: Annotated[int, Query(ge=1, le=365)] = 30) -> Stats:
        """UTC days. Count reported starts and sum only completed, bounded intervals."""
        return await statistics(service, days)

    from . import soundpacks

    soundpacks.install(app, service)
