"""Bounded local snapshots of personal catalog edits, independent of community sync."""

import asyncio
import hashlib
import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import (
    Boolean,
    Column,
    Integer,
    LargeBinary,
    String,
    Table,
    delete,
    func,
    select,
    update,
)
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from . import figures_store as store
from .service import Service, _Media, _Tag

MAX_BYTES = 32 * 1024**2
logger = logging.getLogger(__name__)

policy = Table(
    "figures_automation",
    store.schema,
    Column("id", Integer, primary_key=True),
    Column("hours", Integer, nullable=False),
    Column("keep", Integer, nullable=False),
    Column("preload", Boolean, nullable=False),
    Column("checked_at", String),
    Column("error", String),
)
archives = Table(
    "figures_snapshots",
    store.schema,
    Column("id", Integer, primary_key=True),
    Column("created_at", String, nullable=False),
    Column("digest", String, nullable=False),
    Column("size", Integer, nullable=False),
    Column("entries", Integer, nullable=False),
    Column("pictures", Integer, nullable=False),
    Column("links", Integer, nullable=False),
    Column("data", LargeBinary, nullable=False),
    sqlite_autoincrement=True,
)


class Schedule(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    hours: int = Field(ge=0, le=168)
    keep: int = Field(ge=1, le=16)


class Snapshot(BaseModel):
    id: int
    created_at: str
    size: int
    entries: int
    pictures: int
    links: int


class History(Schedule):
    checked_at: str | None
    error: Literal["limit", "failed"] | None
    snapshots: list[Snapshot]


class Confirm(BaseModel):
    model_config = ConfigDict(extra="forbid")
    replace: Literal["personal-catalog"]


async def setup(service: Service) -> None:
    async with service._db.begin() as conn:
        await conn.execute(
            insert(policy).values(id=1, hours=0, keep=5, preload=False).on_conflict_do_nothing()
        )


async def _prune(session: AsyncSession, keep: int) -> None:
    latest = select(archives.c.id).order_by(archives.c.id.desc()).limit(keep)
    await session.execute(delete(archives).where(archives.c.id.not_in(latest)))


def _encode(data: dict[str, Any]) -> bytes:
    data["links"].sort(key=lambda row: (row["kind"], row["key"]))
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


async def _save(service: Service, session: AsyncSession) -> None:
    """Caller holds the service write lock, so the export cannot span two revisions."""
    # Guard before materializing artwork or metadata. Check actual encoded size below.
    estimate = 0
    for table in (store.items, store.patches, store.images):
        sizes = select(func.sum(func.length(table.c.data)))
        if table is store.items:
            sizes = sizes.where(store.items.c.source == "custom")
        estimate += await session.scalar(sizes) or 0
    if estimate > MAX_BYTES:
        raise HTTPException(413, "Catalog snapshot exceeds 32 MiB")
    personal = await store.export_personal(service)
    encoded = await asyncio.to_thread(_encode, personal)
    if len(encoded) > MAX_BYTES:
        raise HTTPException(413, "Catalog snapshot exceeds 32 MiB")
    digest = hashlib.sha256(encoded).hexdigest()
    latest = await session.scalar(select(archives.c.digest).order_by(archives.c.id.desc()).limit(1))
    now = datetime.now(UTC).isoformat()
    if digest != latest:
        await session.execute(
            insert(archives).values(
                created_at=now,
                digest=digest,
                size=len(encoded),
                entries=len(personal["records"].keys() | personal["patches"].keys()),
                pictures=len(personal["images"]),
                links=len(personal["links"]),
                data=encoded,
            )
        )
        keep = (await session.execute(select(policy.c.keep))).scalar_one()
        await _prune(session, keep)
    await session.execute(update(policy).values(checked_at=now, error=None))


async def _tick(service: Service) -> float | None:
    async with service._write, service._sessions.begin() as session:
        config = (await session.execute(select(policy))).one()
        if not config.hours:
            return None
        interval = config.hours * 3600
        if config.checked_at:
            elapsed = (
                datetime.now(UTC) - datetime.fromisoformat(config.checked_at)
            ).total_seconds()
            if 0 <= elapsed < interval:
                return float(interval - elapsed)
        try:
            await _save(service, session)
        except HTTPException:
            await session.execute(
                update(policy).values(checked_at=datetime.now(UTC).isoformat(), error="limit")
            )
        return float(interval)


async def periodic(service: Service, wake: asyncio.Event) -> None:
    while True:
        wake.clear()
        try:
            delay = await _tick(service)
        except (SQLAlchemyError, OSError, ValueError):
            logger.error("Catalog snapshot failed. Retrying in one hour.")
            delay = 3600
            try:
                async with service._write, service._sessions.begin() as session:
                    await session.execute(update(policy).values(error="failed"))
            except (SQLAlchemyError, OSError, ValueError):
                logger.error("Cannot persist catalog snapshot status.")
        try:
            await asyncio.wait_for(wake.wait(), timeout=delay)
        except TimeoutError:
            pass


async def _restore(service: Service, key: int) -> None:
    async with service._write, service._sessions.begin() as session:
        row = (await session.execute(select(archives).where(archives.c.id == key))).first()
        if not row:
            raise HTTPException(404, "Unknown snapshot")
        if len(row.data) > MAX_BYTES or hashlib.sha256(row.data).hexdigest() != row.digest:
            raise HTTPException(422, "Damaged snapshot")
        # Save an undo point *before* replacement, including when retention is one.
        await _save(service, session)
        await session.execute(delete(store.items).where(store.items.c.source == "custom"))
        for table in (store.patches, store.images, store.links):
            await session.execute(delete(table))
        media = set(await session.scalars(select(_Media.id)))
        tags = set(await session.scalars(select(_Tag.ruid)))
        try:
            payload = await asyncio.to_thread(json.loads, row.data)
            if not await store.restore_personal(session, payload, media, tags):
                await store.bump(session)
        except (ValueError, RecursionError) as exc:
            raise HTTPException(422, "Invalid snapshot") from exc
    await service.record("catalog.updated")


def install(router: APIRouter, service: Service, wake: Callable[[], None]) -> None:
    @router.get("/backups")
    async def history() -> History:
        async with service._db.connect() as conn:
            current = (await conn.execute(select(policy))).one()
            rows = await conn.execute(
                select(*(archives.c[field] for field in Snapshot.model_fields)).order_by(
                    archives.c.id.desc()
                )
            )
            return History(
                hours=current.hours,
                keep=current.keep,
                checked_at=current.checked_at,
                error=current.error,
                snapshots=[Snapshot.model_validate(row) for row in rows.mappings()],
            )

    @router.put("/backups/settings")
    async def configure(body: Schedule) -> History:
        async with service._write, service._sessions.begin() as session:
            await session.execute(update(policy).values(**body.model_dump()))
            await _prune(session, body.keep)
        wake()
        return await history()

    @router.post("/backups")
    async def save() -> History:
        async with service._write, service._sessions.begin() as session:
            await _save(service, session)
        return await history()

    @router.post("/backups/{key}/restore")
    async def restore(key: int, body: Confirm) -> History:
        await _restore(service, key)
        return await history()

    @router.delete("/backups/{key}", status_code=204)
    async def remove(key: int) -> Response:
        async with service._write, service._sessions.begin() as session:
            deleted = await session.scalar(
                delete(archives).where(archives.c.id == key).returning(archives.c.id)
            )
            if deleted is None:
                raise HTTPException(404, "Unknown snapshot")
        return Response(status_code=204)
