"""Read-only integrity scan. Do not retain open transactions during long file reads."""

import asyncio
import hashlib
import re
from collections import Counter
from typing import Any, Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from . import media_catalog, taf, validation
from .service import Service, _Media, _Tag


class Issue(BaseModel):
    kind: Literal[
        "audio_invalid",
        "audio_id_collision",
        "missing_assignment",
        "suspect_uid",
        "image_invalid",
        "cover_invalid",
        "metadata_invalid",
        "payload_invalid",
        "ogg_invalid",
        "ogg_no_eos",
        "ogg_crc_invalid",
        "track_position_invalid",
        "playlist_source_missing",
        "playlist_source_invalid",
        "playlist_limit",
        "metadata_orphan",
    ]
    media_id: str | None = None
    ruid: str | None = None
    chapter: int | None = None
    block: int | None = None


class Checks(BaseModel):
    full_taf_validation: bool = False
    tap_taf_validation: bool = False
    track_pos_taf_validation: bool = False
    pages: int = 0
    sources: int = 0
    positions: int = 0


class Check(BaseModel):
    media: int
    tags: int
    images: int
    issues: list[Issue]
    checks: Checks | None = None


def _digest(text: str) -> bool:
    return bool(re.fullmatch(r"[a-f0-9]{64}", text))


def _scan(
    service: Service,
    items: list[_Media],
    tags: list[_Tag],
    details: dict[str, Any],
    checks: Checks,
) -> Check:
    issues: list[Issue] = []
    ids = Counter(item.audio_id for item in items)
    broken = set()
    images = 0
    collections: dict[str, media_catalog.Record] = {}
    for item in items:
        key = item.id
        if not _digest(key):
            issues.append(Issue(kind="audio_invalid", media_id=key))
            broken.add(key)
            continue
        if ids[item.audio_id] > 1:
            issues.append(Issue(kind="audio_id_collision", media_id=key))
        try:
            if not service._available(key, item.size):
                raise ValueError("Missing or invalid media")
            path = service._files / f"{key}.taf"
            length = taf.timing(path)
            with path.open("rb") as src:
                header = taf._parse_header(src.read(taf.BLOCK))
                if (
                    header.id != item.audio_id
                    or len(header.chapters) != item.chapters
                    or header.length + taf.BLOCK != item.size
                ):
                    raise ValueError("Header mismatch")
                src.seek(0)
                if hashlib.file_digest(src, "sha256").hexdigest() != key:
                    raise ValueError("File mismatch")
                if checks.track_pos_taf_validation:
                    checks.positions += len(length.starts)
                    chapter = validation.bad_chapter(list(header.chapters), length)
                    if chapter is not None:
                        issues.append(
                            Issue(kind="track_position_invalid", media_id=key, chapter=chapter)
                        )
                        broken.add(key)
                if checks.full_taf_validation:
                    src.seek(taf.BLOCK)
                    pages, ended = validation.full_payload(src, header.length, header.digest)
                    checks.pages += pages
                    if not ended:
                        issues.append(
                            Issue(
                                kind="ogg_no_eos",
                                media_id=key,
                                block=(header.length - 1) // taf.BLOCK,
                            )
                        )
        except validation.InvalidPage as error:
            issues.append(
                Issue(
                    kind="ogg_crc_invalid" if error.crc else "ogg_invalid",
                    media_id=key,
                    block=error.block,
                )
            )
            broken.add(key)
        except validation.InvalidPayload:
            issues.append(Issue(kind="payload_invalid", media_id=key))
            broken.add(key)
        except (OSError, ValueError):
            issues.append(Issue(kind="audio_invalid", media_id=key))
            broken.add(key)
        if key in details:
            try:
                entry = media_catalog.Record.model_validate(details[key])
                if key not in broken and len(entry.chapters) != len(length.starts):
                    raise ValueError("Mismatched chapters")
            except ValueError:
                issues.append(Issue(kind="metadata_invalid", media_id=key))
                continue
            if checks.tap_taf_validation and entry.kind in {"playlist", "audiobook"}:
                collections[key] = entry
            if entry.cover_sha256:
                images += 1
                try:
                    media_catalog._check_cover(
                        media_catalog.cover_path(service, key), entry.cover_sha256
                    )
                except (OSError, ValueError):
                    issues.append(Issue(kind="cover_invalid", media_id=key))

    known = {item.id for item in items}
    available = known - broken
    if checks.full_taf_validation:
        for key in sorted(details.keys() - known):
            issues.append(Issue(kind="metadata_orphan", media_id=key if _digest(key) else None))
    for key, collection in collections.items():
        if len(collection.chapters) > 99:
            issues.append(Issue(kind="playlist_limit", media_id=key))
            continue
        for index, track in enumerate(collection.chapters, 1):
            checks.sources += 1
            if track.media_id not in known:
                issues.append(Issue(kind="playlist_source_missing", media_id=key, chapter=index))
            elif track.media_id == key or track.media_id in broken:
                issues.append(Issue(kind="playlist_source_invalid", media_id=key, chapter=index))
    ruids = {tag.ruid for tag in tags}
    for tag in tags:
        key = tag.ruid
        if tag.media_id and tag.media_id not in available:
            issues.append(Issue(kind="missing_assignment", ruid=key, media_id=tag.media_id))
        if not re.fullmatch(r"[a-f0-9]{16}", key) or (
            key[6] in "89abcdef" and key[8:] != "ffffffff" and key[:8] + "ffffffff" in ruids
        ):
            issues.append(Issue(kind="suspect_uid", ruid=key))
        if tag.image_id:
            images += 1
            try:
                if (
                    not _digest(tag.image_id)
                    or service._art.is_symlink()
                    or service._art.is_junction()
                ):
                    raise ValueError("Unexpected image path")
                media_catalog._check_cover(service._art / f"{tag.image_id}.jpg", tag.image_id)
            except (OSError, ValueError):
                issues.append(Issue(kind="image_invalid", ruid=key))
    result = Check(media=len(items), tags=len(tags), images=images, issues=issues)
    if checks.full_taf_validation or checks.track_pos_taf_validation or checks.tap_taf_validation:
        result.checks = checks
    return result


def install(app: FastAPI, service: Service) -> None:
    gate = asyncio.Lock()

    @app.post("/api/library/check", tags=["Library"], response_model_exclude_none=True)
    async def check(
        full_taf_validation: bool = False,
        tap_taf_validation: bool = False,
        track_pos_taf_validation: bool = False,
    ) -> Check:
        """Check all assigned files, cover images and potential UID or audio ID collisions."""
        if gate.locked():
            raise HTTPException(409, "Library check already running")
        async with gate:
            async with service._write, service._sessions() as session:
                items = list(await session.scalars(select(_Media)))
                tags = list(await session.scalars(select(_Tag)))
                details = await media_catalog.export_catalog(service)
            options = Checks(
                full_taf_validation=full_taf_validation,
                tap_taf_validation=tap_taf_validation,
                track_pos_taf_validation=track_pos_taf_validation,
            )
            return await asyncio.to_thread(_scan, service, items, tags, details, options)
