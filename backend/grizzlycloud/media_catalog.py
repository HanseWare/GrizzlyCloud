"""Editable metadata and cover art stored separately from immutable TAF files."""

import asyncio
import hashlib
import io
import re
from collections import defaultdict, deque
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import uuid4

from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter
from sqlalchemy import JSON, Column, MetaData, String, Table, delete, select
from sqlalchemy.dialects.sqlite import insert

from .service import Media, Service, _Event, _Media, _Tag
from .taf import Timing, timing

MAX_COVER = 8 * 1024**2
Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, max_length=180)]
Kind = Literal["track", "playlist", "audiobook", "radio"]

_schema = MetaData()
_records = Table(
    "media_details",
    _schema,
    Column("id", String, primary_key=True),
    Column("data", JSON, nullable=False),
)


class Entry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Title
    media_id: Digest | None = None


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Kind = "track"
    artist: Label = ""
    album: Label = ""
    chapters: list[Entry] = Field(min_length=1, max_length=4096)
    cover_sha256: Digest | None = None


class Chapter(Entry):
    start_ms: int


class Details(BaseModel):
    kind: Kind
    artist: str
    album: str
    duration_ms: int
    cover_url: str | None
    chapters: list[Chapter]


class Changes(BaseModel):
    model_config = ConfigDict(extra="forbid")
    artist: Label | None = None
    album: Label | None = None
    chapter_titles: list[Title] | None = Field(default=None, min_length=1, max_length=4096)


_catalog = TypeAdapter(dict[Digest, Record])


def _safe_folder(folder: Path) -> Path:
    if folder.is_symlink() or folder.is_junction():
        raise ValueError("Media storage must use a regular directory")
    return folder


async def setup(service: Service) -> None:
    _safe_folder(service.data_dir / "covers").mkdir(exist_ok=True, parents=True)
    _safe_folder(service.data_dir / "media")
    async with service._db.begin() as conn:
        await conn.run_sync(_schema.create_all)


def cover_path(service: Service, key: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{64}", key):
        raise ValueError("Invalid media ID")
    return _safe_folder(service.data_dir / "covers") / f"{key}.jpg"


def normalize_image(data: bytes, *, jpeg_only: bool = False, figure: bool = False) -> bytes:
    """Bound decoded dimensions, apply camera rotation and discard all metadata."""
    if len(data) > MAX_COVER:
        raise ValueError("Cover exceeds 8 MiB")
    try:
        formats = ["JPEG"] if jpeg_only else ["JPEG", "PNG", "WEBP"]
        with Image.open(io.BytesIO(data), formats=formats) as image:
            if image.width * image.height > 16_000_000 or getattr(image, "is_animated", False):
                raise ValueError("Expected a still cover up to 16 megapixels")
            image.thumbnail((1200, 1200), Image.Resampling.LANCZOS)
            upright = ImageOps.exif_transpose(image)
            if "A" in upright.getbands() or "transparency" in upright.info:
                rgba = upright.convert("RGBA")
                if figure:
                    # Community renders often sit on a much larger transparent canvas.
                    bounds = rgba.getchannel("A").point(lambda x: 255 if x > 12 else 0).getbbox()
                    if bounds is None:
                        raise ValueError("Empty catalog image")
                    rgba = rgba.crop(bounds)
                rgb = Image.new("RGB", rgba.size, "white")
                rgb.paste(rgba, mask=rgba.getchannel("A"))
            else:
                rgb = upright.convert("RGB")
            rgb.info.clear()
            output = io.BytesIO()
            rgb.save(output, format="JPEG", quality=90)
            return output.getvalue()
    except (OSError, SyntaxError, Image.DecompressionBombError) as error:
        raise ValueError("Invalid JPEG, PNG or WebP cover") from error


def _check_cover(path: Path, expected: str) -> None:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_COVER:
        raise ValueError("Missing or invalid cover")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError("Cover checksum mismatch")
    normalize_image(data, jpeg_only=True)


@lru_cache(maxsize=4096)
def _timing(path: Path, modified: int) -> Timing:
    return timing(path)


def _inspect(media: Media) -> Timing:
    _safe_folder(media.path.parent)
    if media.path.is_symlink() or media.path.stat().st_size != media.size:
        raise ValueError("Library file has changed")
    return _timing(media.path, media.path.stat().st_mtime_ns)


def _describe(key: str, info: Timing, row: Record) -> Details:
    if len(row.chapters) != len(info.starts):
        raise ValueError("Chapter count does not match the TAF")
    url = f"/api/media/{key}/cover?v={row.cover_sha256}" if row.cover_sha256 else None
    return Details(
        kind=row.kind,
        artist=row.artist,
        album=row.album,
        duration_ms=round(info.duration / 48),
        cover_url=url,
        chapters=[
            Chapter(title=c.title, media_id=c.media_id, start_ms=round(start / 48))
            for c, start in zip(row.chapters, info.starts, strict=True)
        ],
    )


def _default(media: Media, info: Timing) -> Record:
    return Record(
        chapters=[
            Entry(
                title=(media.title if len(info.starts) == 1 else f"Chapter {i + 1}")[:180]
                or "Untitled"
            )
            for i in range(len(info.starts))
        ]
    )


async def _load(service: Service, media: Media, info: Timing) -> Record:
    async with service._db.connect() as conn:
        raw = await conn.scalar(select(_records.c.data).where(_records.c.id == media.id))
    return Record.model_validate(raw) if raw else _default(media, info)


async def _save(service: Service, key: str, row: Record) -> None:
    stmt = insert(_records).values(id=key, data=row.model_dump())
    async with service._db.begin() as conn:
        await conn.execute(
            stmt.on_conflict_do_update(index_elements=["id"], set_={"data": stmt.excluded.data})
        )


async def get(service: Service, media: Media) -> Details:
    info = await asyncio.to_thread(_inspect, media)
    return _describe(media.id, info, await _load(service, media, info))


async def all_details(service: Service) -> dict[str, Details]:
    saved = _catalog.validate_python(await export_catalog(service))
    library = (await service.state()).media

    def describe_all() -> dict[str, Details]:
        result = {}
        for item in library:
            path = service.data_dir / "media" / f"{item.id}.taf"
            if path.is_symlink() or not path.is_file():
                continue
            media = Media(**item.model_dump(), path=path)
            try:
                info = _inspect(media)
                result[item.id] = _describe(
                    item.id, info, saved.get(item.id) or _default(media, info)
                )
            except (OSError, ValueError):
                continue
        return result

    return await asyncio.to_thread(describe_all)


async def update(
    service: Service,
    media: Media,
    *,
    changes: Changes | None = None,
    image: bytes | None = None,
    remove: bool = False,
    initial: Record | None = None,
    previous: Media | None = None,
) -> Details:
    async with service._write:
        info = await asyncio.to_thread(_inspect, media)
        if initial:
            # Repeated uploads must preserve edits that users have already made.
            async with service._db.connect() as conn:
                existing = await conn.scalar(
                    select(_records.c.data).where(_records.c.id == media.id)
                )
            if existing:
                return _describe(media.id, info, Record.model_validate(existing))
        row = initial or await _load(service, media, info)
        if previous is not None:
            old = await _load(service, previous, await asyncio.to_thread(_inspect, previous))
            row.artist, row.album = old.artist, old.album
            names: dict[str, deque[str]] = defaultdict(deque)
            for original in old.chapters:
                if original.media_id:
                    names[original.media_id].append(original.title)
            for entry in row.chapters:
                if entry.media_id and names[entry.media_id]:
                    entry.title = names[entry.media_id].popleft()
            if old.cover_sha256:
                path = cover_path(service, previous.id)
                await asyncio.to_thread(_check_cover, path, old.cover_sha256)
                image = await asyncio.to_thread(path.read_bytes)
        if changes:
            if changes.artist is not None:
                row.artist = changes.artist
            if changes.album is not None:
                row.album = changes.album
            if changes.chapter_titles is not None:
                if len(changes.chapter_titles) != len(row.chapters):
                    raise ValueError("Expected one title per existing chapter")
                for chapter, name in zip(row.chapters, changes.chapter_titles, strict=True):
                    chapter.title = name
        cover = cover_path(service, media.id)
        if image is not None:
            row.cover_sha256 = hashlib.sha256(image).hexdigest()
        if remove:
            row.cover_sha256 = None
        result = _describe(media.id, info, row)
        if cover.is_symlink():
            raise ValueError("Unexpected symbolic link for cover")
        # Move the old cover aside until its SQLite reference has committed.
        # Roll back the file operation if writing the catalog fails.
        draft = cover.with_suffix(f".{uuid4().hex}.part")
        backup = draft.with_suffix(".previous")
        try:
            if image is not None:
                with draft.open("xb") as file:
                    file.write(image)
            if (remove or image is not None) and cover.exists():
                cover.replace(backup)
            try:
                if image is not None:
                    draft.replace(cover)
                await _save(service, media.id, row)
            except BaseException:
                if backup.exists():
                    backup.replace(cover)
                elif image is not None:
                    cover.unlink(missing_ok=True)
                raise
            backup.unlink(missing_ok=True)
        finally:
            draft.unlink(missing_ok=True)
    await service.record("media.updated", detail=media.title)
    return result


async def transfer_tags(service: Service, old_id: str, new_id: str) -> None:
    """Atomically switch only the tags still linked to the edited compilation."""
    if old_id == new_id:
        return
    async with service._transaction() as (session, events):
        if not await session.get(_Media, new_id):
            raise ValueError("Compilation was removed during encoding")
        tags = await session.scalars(select(_Tag).where(_Tag.media_id == old_id))
        for tag in tags:
            tag.media_id = new_id
            events.append(_Event(kind="tag.updated", ruid=tag.ruid))


async def export_catalog(service: Service) -> dict[str, Any]:
    async with service._db.connect() as conn:
        rows = await conn.execute(select(_records))
        return {key: data for key, data in rows}


def validate_catalog(catalog: dict[str, Any]) -> None:
    _catalog.validate_python(catalog)


async def import_catalog(service: Service, catalog: dict[str, Any], ids: set[str]) -> None:
    restored = _catalog.validate_python(catalog)
    pending = []
    for key in ids.intersection(restored):
        media = await service.media(key)
        if not media:
            raise ValueError("Missing media for catalog entry")
        row = restored[key]
        _describe(key, await asyncio.to_thread(_inspect, media), row)
        if row.cover_sha256:
            await asyncio.to_thread(_check_cover, cover_path(service, key), row.cover_sha256)
        pending.append({"id": key, "data": row.model_dump()})
    if pending:
        async with service._db.begin() as conn:
            await conn.execute(insert(_records).on_conflict_do_nothing(), pending)


async def remove_details(service: Service, media_id: str) -> None:
    cover = cover_path(service, media_id)
    async with service._db.begin() as conn:
        await conn.execute(delete(_records).where(_records.c.id == media_id))
    cover.unlink(missing_ok=True)
