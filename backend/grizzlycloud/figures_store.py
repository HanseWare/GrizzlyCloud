"""Persistent figure catalog, local choices and backup boundaries."""

import asyncio
import base64
import hashlib
import re
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    Integer,
    LargeBinary,
    MetaData,
    String,
    Table,
    case,
    delete,
    select,
    update,
)
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .figures_catalog import DEFAULT_URL, MAX_ROWS, Figure, Index, Key, Links, Model, Patch, Record
from .media_catalog import MAX_COVER, normalize_image
from .service import Service, _Media, _Tag
from .taf import BLOCK, _parse_header
from .uid import UID

schema = MetaData()
options = Table(
    "figures_settings",
    schema,
    Column("id", Integer, primary_key=True),
    Column("revision", Integer, nullable=False),
    Column("online", Boolean, nullable=False),
    Column("hours", Integer, nullable=False),
    Column("url", String, nullable=False),
    Column("etag", String),
    Column("updated_at", String),
    Column("last_error", String),
)
items = Table(
    "figures_entries",
    schema,
    Column("id", String, primary_key=True),
    Column("source", String, primary_key=True),
    Column("data", JSON, nullable=False),
)
patches = Table(
    "figures_patches",
    schema,
    Column("id", String, primary_key=True),
    Column("data", JSON, nullable=False),
)
images = Table(
    "figures_images",
    schema,
    Column("id", String, primary_key=True),
    Column("digest", String, nullable=False),
    Column("data", LargeBinary, nullable=False),
)
cache = Table(
    "figures_cache",
    schema,
    Column("id", String, primary_key=True),
    Column("stamp", Integer, nullable=False),
    Column("size", Integer, nullable=False),
    Column("data", LargeBinary, nullable=False),
)
links = Table(
    "figures_links",
    schema,
    Column("kind", String, primary_key=True),
    Column("key", String, primary_key=True),
    Column("figure_id", String),
    Column("model", String),
)


observations = Table(
    "figures_observed",
    schema,
    Column("ruid", String, primary_key=True),
    Column("audio_id", Integer, nullable=False),
    Column("checksum", String),
)


async def observed(
    session: AsyncSession, ruid: str, audio_id: int, checksum: str | None = None
) -> None:
    """Remember the latest audio ID, preserving a known hash on duplicate RTNL events."""
    if type(audio_id) is not int or not 0 < audio_id < 2**32:
        return
    valid = checksum.lower() if checksum and re.fullmatch(r"[a-fA-F0-9]{40}", checksum) else None
    stmt = insert(observations).values(
        ruid=UID.from_ruid(ruid).ruid, audio_id=audio_id, checksum=valid
    )
    retained = case((observations.c.audio_id == audio_id, observations.c.checksum), else_=None)
    await session.execute(
        stmt.on_conflict_do_update(
            index_elements=["ruid"], set_={"audio_id": audio_id, "checksum": valid or retained}
        )
    )


async def forget_observation(session: AsyncSession, ruid: str) -> None:
    await session.execute(
        delete(observations).where(observations.c.ruid == UID.from_ruid(ruid).ruid)
    )


async def setup(service: Service) -> None:
    async with service._db.begin() as conn:
        await conn.run_sync(schema.create_all)
        await conn.execute(
            insert(options)
            .values(id=1, revision=1, online=False, hours=0, url=DEFAULT_URL)
            .on_conflict_do_nothing()
        )


async def bump(session: AsyncSession, **values: Any) -> None:
    await session.execute(update(options).values(revision=options.c.revision + 1, **values))


async def settings(service: Service) -> dict[str, Any]:
    async with service._db.connect() as conn:
        return dict((await conn.execute(select(options))).mappings().one())


async def snapshot(service: Service, config: dict[str, Any]) -> Index:
    async with service._db.connect() as conn:
        rows = [
            (key, source, data)
            for key, source, data in await conn.execute(
                select(items).order_by(items.c.source, items.c.id)
            )
        ]
        changes = {key: data for key, data in await conn.execute(select(patches))}
        manual = {key: d for key, d in await conn.execute(select(images.c.id, images.c.digest))}
        cached = set((await conn.scalars(select(cache.c.id))).all())
    return await asyncio.to_thread(Index, rows, changes, manual, cached, config)


async def unlink(session: AsyncSession, kind: str, key: str) -> None:
    await session.execute(delete(links).where(links.c.kind == kind, links.c.key == key))


async def set_model(session: AsyncSession, ruid: str, model: str) -> None:
    """Save an explicit imported model hint. Never guess among variants."""
    model = model.strip()
    if model and len(model) <= 128:
        await session.execute(
            insert(links)
            .values(kind="tag", key=UID.from_ruid(ruid).ruid, model=model)
            .on_conflict_do_nothing()
        )


def _match(
    index: Index, root: Path, media: list[tuple[str, int]]
) -> tuple[dict[str, Figure], dict[str, tuple[int, str]]]:
    matched: dict[str, Figure] = {}
    evidence: dict[str, tuple[int, str]] = {}
    for key, audio in media:
        if audio not in index.audio and audio + 0x50000000 not in index.audio:
            continue
        path = root / (key + ".taf")
        if root.is_symlink() or root.is_junction() or path.is_symlink():
            continue
        try:
            with path.open("rb") as file:
                checksum = _parse_header(file.read(BLOCK)).digest.hex()
        except (ValueError, OSError):
            continue
        evidence[key] = (audio, checksum)
        candidate = index.match(audio, checksum)
        if candidate:
            matched[key] = candidate
    return matched, evidence


async def audio_titles(
    service: Service, index: Index, candidates: list[tuple[str, int]]
) -> dict[str, str]:
    """Resolve decimal file stems only for unambiguous audio matches."""
    async with service._db.connect() as conn:
        manual = set(await conn.scalars(select(links.c.key).where(links.c.kind == "media")))
    eligible = [(key, audio) for key, audio in candidates if key not in manual]
    matches, _ = await asyncio.to_thread(_match, index, service.data_dir / "media", eligible)
    titles = {}
    for key, figure in matches.items():
        episode = figure.episodes.strip()
        series = figure.series.strip()
        if episode and series and series.casefold() not in episode.casefold():
            episode = f"{episode} ({series})"
        titles[key] = (episode or figure.title)[:180]
    return titles


async def assignments(service: Service, index: Index) -> Links:
    async with service._db.connect() as conn:
        media = [
            (key, audio) for key, audio in await conn.execute(select(_Media.id, _Media.audio_id))
        ]
        tags = {ruid: key for ruid, key in await conn.execute(select(_Tag.ruid, _Tag.media_id))}
        manual = (await conn.execute(select(links))).all()
        recent = (await conn.execute(select(observations))).all()
        cached = set(await conn.scalars(select(cache.c.id)))
    auto, evidence = await asyncio.to_thread(_match, index, service.data_dir / "media", media)
    observed_audio = {ruid: (audio, sha) for ruid, audio, sha in recent}
    result = Links(media=auto, tags={}, explicit_media=[], explicit_tags=[])
    for kind, key, figure_id, model in manual:
        if model:
            variants = index.models.get(model.casefold(), [])
            if len(variants) == 1:
                figure_id = variants[0]
            elif variants:
                # A model identifies a family. Only use evidence within that family.
                local = tags.get(key)
                facts = evidence.get(local) if local else observed_audio.get(key)
                if facts:
                    variant = index.match(facts[0], facts[1], variants)
                    if variant:
                        figure_id = variant.id
        if kind == "tag":
            result.explicit_tags.append(key)
            if figure_id in index.items:
                result.tags[key] = index.items[figure_id].public
        elif kind == "media":
            result.explicit_media.append(key)
            result.media.pop(key, None)
            if figure_id in index.items:
                result.media[key] = index.items[figure_id].public
    explicit = set(result.explicit_tags)
    for ruid, media_id in tags.items():
        if ruid not in explicit and media_id in result.media:
            result.tags[ruid] = result.media[media_id]
    for ruid, audio, sha in recent:
        if ruid in tags and not tags[ruid] and ruid not in explicit:
            entry = index.match(audio, sha)
            if entry:
                result.tags[ruid] = entry
    # Cache entries change independently of the catalog revision. Do not fetch
    # a picture just to populate the offline gallery.
    result.cached_covers = sorted(
        {
            figure.id
            for group in (result.tags, result.media)
            for figure in group.values()
            if figure.cover_url and figure.cover_url.partition("?v=")[2] in cached
        }
    )
    return result


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Link(_Strict):
    kind: Literal["tag", "media"]
    key: str
    figure_id: Key | None = None
    model: Model | None = None

    @model_validator(mode="after")
    def check(self) -> "_Link":
        length = 16 if self.kind == "tag" else 64
        if len(self.key) != length or set(self.key) - set("0123456789abcdef"):
            raise ValueError("Invalid catalog link target")
        if bool(self.figure_id) == bool(self.model):
            raise ValueError("Expected one catalog link type")
        return self


class _Art(_Strict):
    digest: Annotated[str, StringConstraints(pattern="^[a-f0-9]{64}$")]
    data: str = Field(max_length=MAX_COVER * 2)


class _Personal(_Strict):
    records: dict[Key, Record] = Field(default_factory=dict, max_length=MAX_ROWS)
    patches: dict[Key, Patch] = Field(default_factory=dict, max_length=MAX_ROWS)
    images: dict[Key, _Art] = Field(default_factory=dict, max_length=MAX_ROWS)
    links: list[_Link] = Field(default_factory=list, max_length=100000)


async def export_personal(service: Service) -> dict[str, Any]:
    async with service._db.connect() as conn:
        custom = await conn.execute(
            select(items.c.id, items.c.data).where(items.c.source == "custom")
        )
        changes = await conn.execute(select(patches))
        pictures = await conn.execute(select(images))
        choices = await conn.execute(select(links))
        return {
            "records": {k: data for k, data in custom},
            "patches": {k: data for k, data in changes},
            "images": {
                k: {"digest": h, "data": base64.b64encode(raw).decode("ascii")}
                for k, h, raw in pictures
            },
            "links": [dict(row._mapping) for row in choices],
        }


def _personal(payload: dict[str, Any]) -> _Personal:
    data = _Personal.model_validate(payload)
    for image in data.images.values():
        raw = base64.b64decode(image.data, validate=True)
        if hashlib.sha256(raw).hexdigest() != image.digest:
            raise ValueError("Invalid figure image checksum")
        normalize_image(raw, jpeg_only=True)
    return data


def validate_personal(personal: dict[str, Any]) -> None:
    _personal(personal)


async def restore_personal(
    session: AsyncSession, personal: dict[str, Any], media_ids: set[str], ruids: set[str]
) -> bool:
    added, _ = await merge_personal(session, personal, media_ids, ruids, [], preview=False)
    return bool(added)


async def merge_personal(
    session: AsyncSession,
    personal: dict[str, Any],
    media_ids: set[str],
    ruids: set[str],
    conflicts: list[str],
    *,
    preview: bool,
) -> tuple[int, int]:
    """Count additions and their picture subset identically for preview and restore."""
    data = await asyncio.to_thread(_personal, personal)
    added = 0
    pictures = 0
    batches: list[tuple[Table, str, list[dict[str, Any]]]] = [
        (
            items,
            "figure",
            [
                {"id": key, "source": "custom", "data": row.model_dump()}
                for key, row in data.records.items()
            ],
        ),
        (
            patches,
            "figure override",
            [
                {"id": key, "data": patch.model_dump(exclude_none=True)}
                for key, patch in data.patches.items()
            ],
        ),
        (
            images,
            "figure picture",
            [
                {"id": key, "digest": img.digest, "data": base64.b64decode(img.data)}
                for key, img in data.images.items()
            ],
        ),
        (
            links,
            "figure link",
            [link.model_dump() for link in data.links],
        ),
    ]
    for table, label, rows in batches:
        if not rows:
            continue
        columns = list(table.primary_key.columns)
        statement = select(*columns)
        if table is items:
            statement = statement.where(items.c.source == "custom")
        known = {tuple(row) for row in await session.execute(statement)}
        pending = []
        for record in rows:
            if table is links:
                key = record["key"]
                targets = media_ids if record["kind"] == "media" else ruids
                if key not in targets:
                    conflicts.append(f"{key}: figure link target missing from archive")
                    continue
            else:
                key = record["id"]
            identity = tuple(record[column.name] for column in columns)
            if identity in known:
                conflicts.append(f"{key}: existing {label} kept")
                continue
            known.add(identity)
            pending.append(record)
        added += len(pending)
        if table is items and len(known) > MAX_ROWS:
            raise ValueError("Too many personal entries")
        if table is images:
            pictures = len(pending)
        if pending and not preview:
            await session.execute(insert(table), pending)
    if added and not preview:
        await bump(session)
    return added, pictures
