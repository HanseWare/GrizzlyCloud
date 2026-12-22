"""Virtual library folders. Names never reach storage paths or filesystem operations."""

import hashlib
import json
import unicodedata
from collections.abc import Awaitable, Callable
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, FastAPI, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import delete, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from .service import Service, _Media

MAX_DEPTH = 12
MAX_FOLDERS = 4096
MAX_MOVE = 1000
FolderId = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
MediaId = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class _Base(DeclarativeBase):
    pass


class _Folder(_Base):
    __tablename__ = "library_folders"
    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    parent_id: Mapped[str | None]


class _Assignment(_Base):
    __tablename__ = "library_folder_assignments"
    media_id: Mapped[str] = mapped_column(primary_key=True)
    folder_id: Mapped[str]


async def setup(service: Service) -> None:
    async with service._db.begin() as conn:
        await conn.run_sync(_Base.metadata.create_all)
        # Keep deletion atomic for every caller, including direct SQLite media cleanup.
        await conn.exec_driver_sql(
            """CREATE TRIGGER IF NOT EXISTS library_folders_media_deleted
            AFTER DELETE ON media BEGIN
                DELETE FROM library_folder_assignments WHERE media_id = OLD.id;
            END"""
        )


def validate_name(name: str) -> str:
    """Return one normalized display label, never a path."""
    if not isinstance(name, str) or not name.isprintable():
        raise ValueError("A printable folder name is required")
    name = unicodedata.normalize("NFC", name).strip()
    if not 1 <= len(name) <= 100 or name.endswith(".") or any(c in name for c in '\\/:*?"<>|'):
        raise ValueError("Use a folder label of 1 to 100 characters without path delimiters")
    return name


class Folder(BaseModel):
    id: FolderId
    name: str
    parent_id: FolderId | None


class Snapshot(BaseModel):
    folders: list[Folder]
    assignments: dict[str, str]
    revision: str


class _Change(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    revision: str = Field(min_length=1, max_length=128)


class FolderChange(_Change):
    name: str = Field(max_length=400)
    parent_id: FolderId | None

    @field_validator("name")
    @classmethod
    def normalize(cls, value: str) -> str:
        return validate_name(value)


class Move(_Change):
    media_ids: list[MediaId] = Field(min_length=1, max_length=MAX_MOVE)
    folder_id: FolderId | None

    @field_validator("media_ids")
    @classmethod
    def distinct(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("Select each title only once")
        return value


async def _snapshot(session: AsyncSession) -> Snapshot:
    folders = [
        Folder.model_validate(row, from_attributes=True)
        for row in await session.scalars(select(_Folder).order_by(_Folder.id))
    ]
    assignments = {
        row.media_id: row.folder_id
        for row in await session.scalars(select(_Assignment).order_by(_Assignment.media_id))
    }
    data = json.dumps(
        [[(row.id, row.name, row.parent_id) for row in folders], assignments],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return Snapshot(
        folders=folders, assignments=assignments, revision=hashlib.sha256(data.encode()).hexdigest()
    )


def _check_destination(snapshot: Snapshot, key: str, body: FolderChange) -> None:
    parents = {folder.id: folder.parent_id for folder in snapshot.folders}
    if body.parent_id is not None and body.parent_id not in parents:
        raise HTTPException(404, "Parent folder not found")
    if any(
        item.id != key
        and item.parent_id == body.parent_id
        and item.name.casefold() == body.name.casefold()
        for item in snapshot.folders
    ):
        raise HTTPException(409, "This folder name is already in use at the destination")
    parents[key] = body.parent_id
    # Moving a subtree can exceed the depth limit even if the new parent is valid.
    for folder_id in parents:
        seen: set[str] = set()
        current: str | None = folder_id
        while current is not None:
            if current in seen:
                raise HTTPException(409, "A folder cannot contain itself")
            seen.add(current)
            if len(seen) > MAX_DEPTH:
                raise HTTPException(422, "Folder depth exceeds 12 levels")
            current = parents[current]


def install(app: FastAPI, service: Service) -> None:
    router = APIRouter(prefix="/api/folders", tags=["Library folders"])

    async def change(
        revision: str, apply: Callable[[AsyncSession, Snapshot], Awaitable[None]]
    ) -> Snapshot:
        async with service._write, service._sessions.begin() as session:
            before = await _snapshot(session)
            if revision != before.revision:
                raise HTTPException(409, "Folders changed. Reload before saving")
            await apply(session, before)
            await session.flush()
            after = await _snapshot(session)
        if after.revision != before.revision:
            await service.record("library.updated")
        return after

    @router.get("")
    async def read() -> Snapshot:
        async with service._write, service._sessions() as session:
            return await _snapshot(session)

    @router.post("")
    async def create(body: FolderChange) -> Snapshot:
        async def apply(session: AsyncSession, before: Snapshot) -> None:
            if len(before.folders) >= MAX_FOLDERS:
                raise HTTPException(409, "Folder limit reached")
            key = uuid4().hex
            _check_destination(before, key, body)
            session.add(_Folder(id=key, name=body.name, parent_id=body.parent_id))

        return await change(body.revision, apply)

    @router.post("/move")
    async def move(body: Move) -> Snapshot:
        """Assign a selection atomically, or move to the library root with a null folder."""

        async def apply(session: AsyncSession, before: Snapshot) -> None:
            if body.folder_id is not None and not any(
                item.id == body.folder_id for item in before.folders
            ):
                raise HTTPException(404, "Destination folder not found")
            found = set(
                await session.scalars(select(_Media.id).where(_Media.id.in_(body.media_ids)))
            )
            if len(found) != len(body.media_ids):
                raise HTTPException(404, "Media not found")
            if body.folder_id is None:
                await session.execute(
                    delete(_Assignment).where(_Assignment.media_id.in_(body.media_ids))
                )
            else:
                statement = insert(_Assignment).on_conflict_do_update(
                    index_elements=["media_id"], set_={"folder_id": body.folder_id}
                )
                await session.execute(
                    statement,
                    [{"media_id": key, "folder_id": body.folder_id} for key in body.media_ids],
                )

        return await change(body.revision, apply)

    @router.put("/{folder_id}")
    async def rename(folder_id: FolderId, body: FolderChange) -> Snapshot:
        async def apply(session: AsyncSession, before: Snapshot) -> None:
            folder = await session.get(_Folder, folder_id)
            if folder is None:
                raise HTTPException(404, "Folder not found")
            _check_destination(before, folder_id, body)
            folder.name = body.name
            folder.parent_id = body.parent_id

        return await change(body.revision, apply)

    @router.delete("/{folder_id}")
    async def remove(
        folder_id: FolderId, revision: Annotated[str, Query(min_length=1, max_length=128)]
    ) -> Snapshot:
        async def apply(session: AsyncSession, before: Snapshot) -> None:
            folder = await session.get(_Folder, folder_id)
            if folder is None:
                raise HTTPException(404, "Folder not found")
            if folder_id in before.assignments.values() or any(
                item.parent_id == folder_id for item in before.folders
            ):
                raise HTTPException(409, "Only empty folders can be deleted")
            await session.delete(folder)

        return await change(revision, apply)

    app.include_router(router)
