"""Offline-first public figure catalog and private per-installation edits."""

import asyncio
import hashlib
import json
import logging
import time
from copy import copy
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Annotated, Literal
from weakref import WeakKeyDictionary

from fastapi import APIRouter, FastAPI, File, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.exc import SQLAlchemyError

from . import figures_backups as backups
from . import figures_fetch as network
from . import figures_store as store
from .figures_catalog import (
    DEFAULT_URL,
    MAX_IMPORT,
    MAX_ROWS,
    Figure,
    Index,
    Key,
    Links,
    Listing,
    Patch,
    Results,
    Status,
    cover_key,
    parse,
)
from .figures_store import (
    export_personal,
    forget_observation,
    observed,
    restore_personal,
    set_model,
    unlink,
    validate_personal,
)
from .media_catalog import MAX_COVER, normalize_image
from .service import MediaInfo, Service, _Media, _Tag
from .uid import UID

__all__ = [
    "export_personal",
    "forget_observation",
    "install",
    "observed",
    "restore_personal",
    "set_model",
    "setup",
    "shutdown",
    "unlink",
    "validate_personal",
]

CACHE_LIMIT = 256 * 1024**2
CACHE_TTL = 14 * 86400


class PreloadStatus(BaseModel):
    state: Literal["idle", "running", "completed", "cancelled", "timeout", "failed"] = "idle"
    total: int = 0
    done: int = 0
    failed: int = 0
    remaining: int = 0


class PreloadInfo(BaseModel):
    automatic: bool
    cached: int
    size: int
    progress: PreloadStatus


@dataclass
class _Runtime:
    snapshot: Index | None = None
    rebuild: asyncio.Lock = field(default_factory=asyncio.Lock)
    sync: asyncio.Lock = field(default_factory=asyncio.Lock)
    downloads: asyncio.Semaphore = field(default_factory=lambda: asyncio.Semaphore(4))
    locks: list[asyncio.Lock] = field(default_factory=lambda: [asyncio.Lock() for _ in range(32)])
    failures: dict[str, float] = field(default_factory=dict)
    timer: asyncio.Task[None] | None = None
    backup_timer: asyncio.Task[None] | None = None
    backup_wake: asyncio.Event = field(default_factory=asyncio.Event)
    preload: asyncio.Task[None] | None = None
    progress: PreloadStatus = field(default_factory=PreloadStatus)
    control: asyncio.Lock = field(default_factory=asyncio.Lock)


_runtime: WeakKeyDictionary[Service, _Runtime] = WeakKeyDictionary()


async def setup(service: Service) -> None:
    await store.setup(service)
    await backups.setup(service)
    rt = _runtime[service] = _Runtime()
    rt.backup_timer = asyncio.create_task(backups.periodic(service, rt.backup_wake))
    await _schedule(service)


async def shutdown(service: Service) -> None:
    rt = _runtime.get(service)
    if rt:
        tasks = [task for task in (rt.timer, rt.backup_timer, rt.preload) if task]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        _runtime.pop(service, None)


async def _schedule(service: Service) -> None:
    rt = _runtime[service]
    if rt.timer:
        rt.timer.cancel()
        await asyncio.gather(rt.timer, return_exceptions=True)
        rt.timer = None
    hours = (await store.settings(service))["hours"]
    if hours:
        rt.timer = asyncio.create_task(_periodic(service, hours * 3600))


async def _periodic(service: Service, interval: int) -> None:
    while True:
        config = await store.settings(service)
        stamp = config["updated_at"]
        if stamp and not config["last_error"]:
            elapsed = (datetime.now(UTC) - datetime.fromisoformat(stamp)).total_seconds()
            await asyncio.sleep(max(0, interval - elapsed))
        elif config["last_error"]:
            await asyncio.sleep(interval)
        try:
            await _refresh(service, None)
        except (network.DownloadError, ValueError):
            # The last usable snapshot stays in SQLite. Retry at the next interval.
            continue


async def _index(service: Service) -> Index:
    rt = _runtime[service]
    async with rt.rebuild:
        opts = await store.settings(service)
        if rt.snapshot is None or opts["revision"] != rt.snapshot.revision:
            rt.snapshot = await store.snapshot(service, opts)
        return rt.snapshot


async def display_titles(service: Service, media: list[MediaInfo]) -> None:
    """Resolve imported audio IDs on response objects, preserving stored titles and backups."""
    candidates = [(m.id, m.audio_id) for m in media if m.title == str(m.audio_id)]
    if not candidates:
        return
    resolved = await store.audio_titles(service, await _index(service), candidates)
    for item in media:
        if item.id in resolved:
            item.title = resolved[item.id]


async def _changed(service: Service) -> None:
    await service.record("catalog.updated")


async def _refresh(service: Service, url: str | None) -> None:
    rt = _runtime[service]
    async with rt.sync:
        current = await store.settings(service)
        target = network.source_url(current["url"] if url is None else url or DEFAULT_URL)
        try:
            etag = current["etag"] if current["url"] == target else None
            raw, validator = await network.fetch_json(target, etag)
            records = await asyncio.to_thread(parse, raw) if raw is not None else None
        except (network.DownloadError, ValueError) as error:
            message = (
                "Unable to download catalog"
                if isinstance(error, network.DownloadError)
                else "Invalid catalog file"
            )
            async with service._write, service._sessions.begin() as session:
                await store.bump(session, last_error=message)
            await _changed(service)
            raise
        async with service._write, service._sessions.begin() as session:
            if records is not None:
                await session.execute(
                    delete(store.items).where(store.items.c.source == "community")
                )
                await session.execute(
                    insert(store.items),
                    [
                        {"id": k, "source": "community", "data": v.model_dump()}
                        for k, v in records.items()
                    ],
                )
            await store.bump(
                session,
                url=target,
                etag=validator,
                updated_at=datetime.now(UTC).isoformat(),
                last_error=None,
            )
        await _start_preload(service, automatic=True)
        await _changed(service)


async def _lookup(service: Service, key: str) -> Listing:
    item = (await _index(service)).items.get(key)
    if not item:
        raise HTTPException(404, "Unknown figure")
    return item


async def _cover(
    service: Service, item: Listing, *, preload: bool = False, local_only: bool = False
) -> bytes:
    rt = _runtime[service]
    if item.public.cover_custom:
        async with service._db.connect() as conn:
            data = await conn.scalar(
                select(store.images.c.data).where(store.images.c.id == item.public.id)
            )
        if data:
            return bytes(data)
    if not item.pic:
        raise HTTPException(404, "No cover")
    key = cover_key(item.pic)
    async with rt.locks[int(key[:2], 16) % len(rt.locks)]:
        async with service._db.connect() as conn:
            cached = (
                await conn.execute(select(store.cache).where(store.cache.c.id == key))
            ).first()
        if local_only:
            if not cached:
                raise HTTPException(404, "No cached cover")
            return bytes(cached.data)
        if cached and time.time() - cached.stamp < CACHE_TTL:
            return bytes(cached.data)
        if (
            rt.failures.get(key, 0) > time.monotonic()
            or not (await store.settings(service))["online"]
        ):
            if cached and not preload:
                return bytes(cached.data)
            raise HTTPException(404, "No cached cover")
        try:
            async with rt.downloads:
                if not (await store.settings(service))["online"]:
                    raise HTTPException(404, "Cover downloads disabled")
                image = await network.fetch_cover(item.pic)
        except network.DownloadError as error:
            rt.failures[key] = time.monotonic() + 600
            if cached and not preload:
                return bytes(cached.data)
            raise HTTPException(502, "Cover unavailable") from error
        async with service._write, service._sessions.begin() as session:
            await session.execute(
                insert(store.cache)
                .prefix_with("OR REPLACE")
                .values(id=key, data=image, stamp=int(time.time()), size=len(image))
            )
            size = await session.scalar(select(func.sum(store.cache.c.size))) or 0
            if size > CACHE_LIMIT:
                ordered = await session.execute(
                    select(store.cache.c.id, store.cache.c.size)
                    .where(store.cache.c.id != key)
                    .order_by(store.cache.c.stamp)
                )
                remove = []
                for old, n in ordered:
                    remove.append(old)
                    size -= n
                    if size <= CACHE_LIMIT:
                        break
                await session.execute(delete(store.cache).where(store.cache.c.id.in_(remove)))
        return image


async def _preload(service: Service, limit: int) -> None:
    rt = _runtime[service]
    progress = rt.progress
    try:
        async with asyncio.timeout(900):
            index = await _index(service)
            async with service._db.connect() as conn:
                existing = set(
                    await conn.scalars(
                        select(store.cache.c.id).where(
                            store.cache.c.stamp > time.time() - CACHE_TTL
                        )
                    )
                )
            pending: dict[str, Listing] = {}
            now = time.monotonic()
            for item in index.ordered:
                if item.pic and not item.public.cover_custom:
                    key = cover_key(item.pic)
                    if key not in existing and rt.failures.get(key, 0) <= now:
                        pending[key] = item
            progress.total = min(len(pending), limit)
            progress.remaining = len(pending) - progress.total
            for item in list(pending.values())[:limit]:
                if progress.done:
                    await asyncio.sleep(0.25)
                # Re-check artwork after concurrent personal edits or a catalog refresh.
                current = (await _index(service)).items.get(item.public.id)
                if current and current.pic == item.pic and not current.public.cover_custom:
                    try:
                        await _cover(service, current, preload=True)
                    except HTTPException:
                        progress.failed += 1
                progress.done += 1
            progress.state = "completed"
    except asyncio.CancelledError:
        progress.state = "cancelled"
        raise
    except TimeoutError:
        progress.state = "timeout"
    except (SQLAlchemyError, OSError, ValueError):
        logging.getLogger(__name__).error("Catalog cover preload failed.")
        progress.state = "failed"


async def _start_preload(service: Service, limit: int = 100, *, automatic: bool = False) -> None:
    rt = _runtime[service]
    async with rt.control:
        if automatic:
            async with service._db.connect() as conn:
                if not await conn.scalar(select(backups.policy.c.preload)):
                    return
        if not (await store.settings(service))["online"] or (rt.preload and not rt.preload.done()):
            if automatic:
                return
            raise HTTPException(409, "Cover downloads disabled or preload already running")
        rt.progress = PreloadStatus(state="running")
        rt.preload = asyncio.create_task(_preload(service, limit))


async def _cancel_preload(service: Service) -> None:
    rt = _runtime[service]
    async with rt.control:
        if rt.preload and not rt.preload.done():
            rt.preload.cancel()
            await asyncio.gather(rt.preload, return_exceptions=True)
            rt.progress.state = "cancelled"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Preload(_Strict):
    limit: int = Field(default=100, strict=True, ge=1, le=500)


class Settings(_Strict):
    cache_preload: bool | None = Field(default=None, strict=True)
    online_covers: bool | None = Field(default=None, strict=True)
    auto_update_hours: int | None = Field(default=None, strict=True, ge=0, le=168)


class Refresh(_Strict):
    url: str | None = Field(default=None, max_length=2048)


class Selection(_Strict):
    figure_id: Key | None


async def _link(
    service: Service, kind: Literal["tag", "media"], key: str, selection: Selection
) -> None:
    if selection.figure_id:
        await _lookup(service, selection.figure_id)
    async with service._write, service._sessions.begin() as session:
        target = await session.get(_Tag, key) if kind == "tag" else await session.get(_Media, key)
        if not target:
            raise HTTPException(404, "Unknown library item or tag")
        await store.unlink(session, kind, key)
        if selection.figure_id:
            await session.execute(
                insert(store.links).values(kind=kind, key=key, figure_id=selection.figure_id)
            )
    await _changed(service)


def install(app: FastAPI, service: Service) -> None:
    router = APIRouter(prefix="/api/catalog", tags=["Figure catalog"])

    backups.install(router, service, lambda: _runtime[service].backup_wake.set())

    @router.get("/preload")
    async def preload_info() -> PreloadInfo:
        async with service._db.connect() as conn:
            automatic = bool(await conn.scalar(select(backups.policy.c.preload)))
            count, size = (
                await conn.execute(
                    select(func.count(store.cache.c.id), func.sum(store.cache.c.size))
                )
            ).one()
        return PreloadInfo(
            automatic=automatic, cached=count, size=size or 0, progress=_runtime[service].progress
        )

    @router.post("/preload", status_code=202)
    async def start_preload(body: Preload) -> PreloadInfo:
        await _start_preload(service, body.limit)
        return await preload_info()

    @router.delete("/preload")
    async def cancel_preload() -> PreloadInfo:
        await _cancel_preload(service)
        return await preload_info()

    @router.get("")
    async def search(
        q: Annotated[str, Query(max_length=180)] = "",
        language: str = "",
        category: str = "",
        audio_id: Annotated[int | None, Query(ge=0, le=4294967295)] = None,
        offset: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=100)] = 36,
        custom: bool | None = None,
    ) -> Results:
        index = await _index(service)
        if custom is not None:
            index = copy(index)
            index.ordered = [item for item in index.ordered if item.public.custom == custom]
        return index.search(q, language, category, audio_id, offset, limit)

    @router.get("/export/custom", response_class=Response)
    async def export_custom() -> Response:
        """Export the effective personal entries without local artwork or associations."""
        entries = []
        for listing in (await _index(service)).ordered:
            figure = listing.public
            if not figure.custom:
                continue
            hashes = {key: sorted(values) for key, values in listing.checksums.items()}
            entries.append(
                {
                    **figure.model_dump(
                        include={
                            "model",
                            "title",
                            "series",
                            "episodes",
                            "language",
                            "category",
                            "tracks",
                        }
                    ),
                    "pic": listing.pic,
                    "audio_id": [str(key) for key in figure.audio_ids],
                    "hash": [
                        hashes[key].pop(0) if hashes.get(key) else "" for key in figure.audio_ids
                    ],
                }
            )
        return Response(
            json.dumps(entries, ensure_ascii=False),
            media_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="tonies.custom.json"'},
        )

    @router.get("/status")
    async def status() -> Status:
        return (await _index(service)).status

    @router.put("/settings")
    async def configure(body: Settings) -> Status:
        changes: dict[str, bool | int] = {}
        if body.online_covers is not None:
            changes["online"] = body.online_covers
        if body.auto_update_hours is not None:
            changes["hours"] = body.auto_update_hours
        async with service._write, service._sessions.begin() as session:
            if body.cache_preload is not None or body.online_covers is False:
                online = body.online_covers
                if online is None:
                    online = bool(await session.scalar(select(store.options.c.online)))
                if body.cache_preload and not online:
                    raise HTTPException(409, "Cover downloads disabled")
                await session.execute(
                    update(backups.policy).values(preload=bool(body.cache_preload))
                )
            await store.bump(session, **changes)
        if body.online_covers is False:
            await _cancel_preload(service)
        if "hours" in changes:
            await _schedule(service)
        await _changed(service)
        return await status()

    @router.post("/refresh")
    async def refresh(body: Refresh | None = None) -> Status:
        try:
            await _refresh(service, body.url if body else None)
        except ValueError as exc:
            raise HTTPException(422, "Invalid HTTPS URL or catalog data") from exc
        except network.DownloadError as exc:
            raise HTTPException(502, str(exc)) from exc
        return await status()

    @router.post("/import")
    async def import_custom(file: Annotated[UploadFile, File()]) -> Status:
        """Merge custom entries by model. The remote catalog remains untouched."""
        raw = await file.read(MAX_IMPORT + 1)
        if len(raw) > MAX_IMPORT:
            raise HTTPException(413, "Catalog exceeds 32 MiB")
        try:
            values = await asyncio.to_thread(parse, raw)
        except ValueError as exc:
            raise HTTPException(422, "Invalid or ambiguous catalog data") from exc
        async with service._write, service._sessions.begin() as session:
            current = set(
                await session.scalars(
                    select(store.items.c.id).where(store.items.c.source == "custom")
                )
            )
            if len(current.union(values)) > MAX_ROWS:
                raise HTTPException(422, "Too many personal entries")
            await session.execute(
                insert(store.items).prefix_with("OR REPLACE"),
                [{"id": k, "source": "custom", "data": v.model_dump()} for k, v in values.items()],
            )
            await store.bump(session)
        await _start_preload(service, automatic=True)
        await _changed(service)
        return await status()

    @router.get("/links")
    async def choices() -> Links:
        return await store.assignments(service, await _index(service))

    @router.put("/tags/{ruid}", status_code=204)
    async def select_tag(ruid: str, choice: Selection) -> Response:
        try:
            key = UID.from_ruid(ruid).ruid
        except ValueError as exc:
            raise HTTPException(422, "Invalid rUID") from exc
        await _link(service, "tag", key, choice)
        return Response(status_code=204)

    @router.put("/media/{media_id}", status_code=204)
    async def select_media(media_id: str, choice: Selection) -> Response:
        await _link(service, "media", media_id, choice)
        return Response(status_code=204)

    @router.get("/{key}")
    async def entry(key: str) -> Figure:
        return (await _lookup(service, key)).public

    @router.put("/{key}/override")
    async def customize(key: str, changes: Patch) -> Figure:
        await entry(key)
        async with service._write, service._sessions.begin() as session:
            current = await session.scalar(
                select(store.patches.c.data).where(store.patches.c.id == key)
            )
            data = {**(current or {}), **changes.model_dump(exclude_none=True)}
            await session.execute(
                insert(store.patches).prefix_with("OR REPLACE").values(id=key, data=data)
            )
            await store.bump(session)
        await _changed(service)
        return await entry(key)

    @router.delete("/{key}/override", status_code=204)
    async def reset(key: str) -> Response:
        await entry(key)
        async with service._write, service._sessions.begin() as session:
            await session.execute(delete(store.patches).where(store.patches.c.id == key))
            await store.bump(session)
        await _changed(service)
        return Response(status_code=204)

    @router.get(
        "/{key}/cover", response_class=Response, responses={200: {"content": {"image/jpeg": {}}}}
    )
    async def cover(key: str, local_only: bool = False) -> Response:
        data = await _cover(service, await _lookup(service, key), local_only=local_only)
        return Response(
            content=data,
            media_type="image/jpeg",
            headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"},
        )

    @router.put("/{key}/cover")
    async def custom_image(key: str, file: Annotated[UploadFile, File()]) -> Figure:
        await entry(key)
        raw = await file.read(MAX_COVER + 1)
        if len(raw) > MAX_COVER:
            raise HTTPException(413, "Cover exceeds 8 MiB")
        try:
            data = await asyncio.to_thread(normalize_image, raw)
        except ValueError as exc:
            raise HTTPException(422, "Invalid still image") from exc
        async with service._write, service._sessions.begin() as session:
            await session.execute(
                insert(store.images)
                .prefix_with("OR REPLACE")
                .values(id=key, digest=hashlib.sha256(data).hexdigest(), data=data)
            )
            await store.bump(session)
        await _changed(service)
        return await entry(key)

    @router.delete("/{key}/cover")
    async def reset_image(key: str) -> Figure:
        await entry(key)
        async with service._write, service._sessions.begin() as session:
            await session.execute(delete(store.images).where(store.images.c.id == key))
            await store.bump(session)
        await _changed(service)
        return await entry(key)

    @router.delete("/{key}", status_code=204)
    async def remove_custom(key: str) -> Response:
        value = await entry(key)
        if value.source != "custom":
            raise HTTPException(409, "Cannot remove community entries individually")
        async with service._write, service._sessions.begin() as session:
            await session.execute(
                delete(store.items).where(store.items.c.id == key, store.items.c.source == "custom")
            )
            if not await session.scalar(select(store.items.c.id).where(store.items.c.id == key)):
                for table in (store.patches, store.images):
                    await session.execute(delete(table).where(table.c.id == key))
                await session.execute(delete(store.links).where(store.links.c.figure_id == key))
            await store.bump(session)
        await _changed(service)
        return Response(status_code=204)

    app.include_router(router)
