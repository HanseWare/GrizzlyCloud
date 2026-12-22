"""Exchange user-supplied V1 sounds. Only validated numeric slots enter the assignment store."""

import asyncio
import hashlib
import io
import re
import stat
import tempfile
import zlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, BinaryIO, Literal, cast
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from fastapi import FastAPI, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from starlette.datastructures import UploadFile

from .media_catalog import Digest
from .service import Service, _Event, _Media, _Tag
from .taf import BLOCK, TafInfo, stage_taf, timing

MAX_PACK = 64 * 1024**2
MAX_SOUND = 8 * 1024**2
SLOTS = {f"{bank:08x}{slot:08x}" for bank in range(4) for slot in range(25)}
Bank = Annotated[int, Query(ge=0, le=3)]
Slot = Annotated[str, Field(pattern=r"^0000000[0-3]000000(?:0[0-9a-f]|1[0-8])$")]


class Unlink(BaseModel):
    slots: dict[Slot, Digest] = Field(min_length=1, max_length=100)


class Entry(BaseModel):
    slot: str
    audio_id: int
    duration_ms: int
    previous: str | None
    status: Literal["new", "same", "conflict"]


class Report(BaseModel):
    revision: str
    entries: list[Entry]
    changed: int = 0


def _slot(filename: str, bank: int) -> str:
    name = filename.lower().removesuffix(".taf")
    if re.fullmatch(r"[a-f0-9]{8}", name):
        name = f"{bank:08x}" + name
    elif re.fullmatch(r"(?:content/)?[a-f0-9]{8}/[a-f0-9]{8}", name):
        name = name.removeprefix("content/").replace("/", "")
    if name not in SLOTS:
        raise ValueError("Invalid system slot")
    return name


def _stage(
    uploads: list[UploadFile],
    root: Path,
    bank: int,
) -> dict[str, tuple[TafInfo, int]]:
    staged: dict[str, tuple[TafInfo, int]] = {}
    total = 0

    def add(name: str, file: BinaryIO, size: int) -> None:
        nonlocal total
        slot = _slot(name, bank)
        total += size
        if slot in staged or not 0 < size <= MAX_SOUND or total > MAX_PACK:
            raise ValueError("Invalid sound pack limits or duplicate slot")
        path = root / slot
        info = stage_taf(file, path)
        staged[slot] = info, round(timing(path).duration / 48)

    if len(uploads) == 1 and (uploads[0].filename or "").lower().endswith(".zip"):
        with ZipFile(uploads[0].file) as archive:
            if len(archive.infolist()) > 105:
                raise ValueError("Too many entries")
            for member in archive.infolist():
                name = member.filename
                if member.orig_filename != name or stat.S_ISLNK(member.external_attr >> 16):
                    raise ValueError("Invalid archive entry")
                if member.is_dir() and re.fullmatch(
                    r"(?:content/)?(?:0000000[0-3]/)?", name, re.IGNORECASE
                ):
                    continue
                if member.compress_type not in (ZIP_STORED, ZIP_DEFLATED) or member.flag_bits & 1:
                    raise ValueError("Unsupported compression")
                with archive.open(member) as source:
                    add(name, cast(BinaryIO, source), member.file_size)
    else:
        for upload in uploads:
            add(upload.filename or "", upload.file, upload.size or 0)
    if not staged:
        raise ValueError("Empty sound pack")
    return staged


async def _merge(
    service: Service,
    root: Path,
    staged: dict[str, tuple[TafInfo, int]],
    revision: str | None,
    replace: bool,
) -> Report:
    async with service._transaction() as (session, events):
        tags = {
            row.ruid: row
            for row in await session.scalars(select(_Tag).where(_Tag.ruid.in_(list(staged))))
        }
        entries = []
        signature = hashlib.sha256()
        for key in sorted(staged):
            info, duration = staged[key]
            old = tags[key].media_id if key in tags else None
            signature.update(f"{key}:{info.id}:{old};".encode())
            entries.append(
                Entry(
                    slot=key,
                    audio_id=info.audio_id,
                    duration_ms=duration,
                    previous=old,
                    status="same" if old == info.id else "conflict" if old else "new",
                )
            )
        report = Report(entries=entries, revision=signature.hexdigest())
        if revision is None:
            return report
        if revision != report.revision:
            raise HTTPException(409, "Sound pack or assignments changed. Preview again.")
        for entry in entries:
            if entry.status == "same" or (entry.status == "conflict" and not replace):
                continue
            key = entry.slot
            info, _ = staged[key]
            label = f"V1 · {int(key[:8], 16)} / {int(key[8:], 16)}"
            if not await session.get(_Media, info.id):
                session.add(
                    _Media(
                        id=info.id,
                        title=label,
                        size=info.size,
                        audio_id=info.audio_id,
                        chapters=info.chapters,
                        created_at=datetime.now(UTC).isoformat(),
                    )
                )
                await session.flush()
            if not service._available(info.id, info.size):
                (root / key).replace(service._files / f"{info.id}.taf")
            if key not in tags:
                tags[key] = _Tag(ruid=key, name=label)
                session.add(tags[key])
            tags[key].media_id = info.id
            events.append(_Event(kind="tag.updated", ruid=key))
            report.changed += 1
        if report.changed:
            events.append(_Event(kind="library.updated", detail="V1 sounds"))
        return report


def _export(items: list[tuple[str, Path, int]]) -> bytes:
    output = io.BytesIO()
    with ZipFile(output, "w") as archive:
        for key, path, size in items:
            if path.is_symlink() or not path.is_file() or path.stat().st_size != size:
                raise ValueError("Missing sound")
            archive.write(path, f"{key[:8]}/{key[8:].upper()}")
    return output.getvalue()


def install(app: FastAPI, service: Service) -> None:
    @app.get("/api/sounds/pack", tags=["System sounds"])
    async def download_pack(bank: Bank | None = None) -> Response:
        """Export assigned V1 slots only. Omit the bank to include all four folders."""
        keys = [key for key in SLOTS if bank is None or int(key[:8], 16) == bank]
        async with service._sessions() as session:
            rows = await session.execute(
                select(_Tag.ruid, _Media.id, _Media.size)
                .join(_Media)
                .where(_Tag.ruid.in_(keys))
                .order_by(_Tag.ruid)
            )
            items = [(key, service._files / f"{digest}.taf", size) for key, digest, size in rows]
        if not items:
            raise HTTPException(404, "No local sounds")
        if sum(size for _, _, size in items) > MAX_PACK or any(
            size > MAX_SOUND for _, _, size in items
        ):
            raise HTTPException(413, "Pack exceeds sound limits")
        try:
            content = await asyncio.to_thread(_export, items)
        except (OSError, ValueError) as exc:
            raise HTTPException(409, "A sound is unavailable") from exc
        return Response(
            content,
            media_type="application/zip",
            headers={
                "Content-Disposition": 'attachment; filename="sounds-v1.zip"',
                "Cache-Control": "no-store",
            },
        )

    @app.post("/api/sounds/pack", response_model=Report, tags=["System sounds"])
    async def upload_pack(
        request: Request,
        bank: Bank = 0,
        replace: bool = False,
        revision: Annotated[str | None, Query(pattern="^[a-f0-9]{64}$")] = None,
        listen: Slot | None = None,
    ) -> Report | Response:
        """Preview multipart files, request one Ogg sample or apply a reviewed revision."""
        size = request.headers.get("content-length", "")
        if not re.fullmatch("[0-9]{1,10}", size):
            raise HTTPException(411, "Content length required")
        if int(size) > MAX_PACK + 128 * 1024:
            raise HTTPException(413, "Pack exceeds 64 MiB")
        with tempfile.TemporaryDirectory(dir=service._files, prefix="sounds-") as tmp:
            root = Path(tmp)
            try:
                async with request.form(max_files=100, max_fields=0) as form:
                    uploads = [f for f in form.getlist("files") if isinstance(f, UploadFile)]
                    staged = await asyncio.to_thread(_stage, uploads, root, bank)
            except (
                ValueError,
                BadZipFile,
                EOFError,
                OSError,
                zlib.error,
                NotImplementedError,
            ) as exc:
                raise HTTPException(
                    422, "Invalid TAF, slot name, archive or duplicate slot"
                ) from exc
            if listen is not None:
                if listen not in staged:
                    raise HTTPException(404, "Unknown sound")
                data = await asyncio.to_thread((root / listen).read_bytes)
                return Response(
                    data[BLOCK:], media_type="audio/ogg", headers={"Cache-Control": "no-store"}
                )
            return await _merge(service, root, staged, revision, replace)

    @app.post("/api/sounds/unlink", tags=["System sounds"], status_code=204)
    async def unlink_slots(body: Unlink) -> Response:
        """Remove only the reviewed assignments. Keep tags, library titles and photos."""
        async with service._transaction() as (session, events):
            for key, expected in body.slots.items():
                tag = await session.get(_Tag, key)
                if not tag or tag.media_id != expected:
                    raise HTTPException(409, "Assignment changed")
                tag.media_id = None
                events.append(_Event(kind="tag.updated", ruid=key))
        return Response(status_code=204)
