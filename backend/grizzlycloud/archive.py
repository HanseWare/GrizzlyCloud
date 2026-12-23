"""Portable media archives. Never extract user-supplied paths or copy a raw database."""

import asyncio
import hashlib
import json
import re
import stat
import tempfile
import zlib
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Annotated, Any, BinaryIO, Literal, cast
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile, ZipInfo

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from starlette.background import BackgroundTask

from . import archive_figures, archive_folders, figures, figures_store, media_catalog
from .boxes import is_original
from .service import Service, _Event, _Media, _Tag
from .taf import MAX_SIZE, TafInfo, stage_taf, timing
from .uid import UID
from .zip_read import read_member

MAX_ARCHIVE = 4 * 1024**3
MAX_ITEMS = 20000
MAX_PERSONAL = 128 * 1024**2
MAX_MANIFEST = 16 * 1024**2
Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]


class _Schema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _File(_Schema):
    title: str = Field(min_length=1, max_length=180)
    created_at: str = Field(max_length=60)


class _Figure(_Schema):
    nocloud: bool | None = Field(default=None, strict=True)
    live: bool | None = Field(default=None, strict=True)
    claimed: bool | None = Field(default=None, strict=True)
    shuffle: bool | None = Field(default=None, strict=True)
    name: str = Field(max_length=120, default="")
    media_id: Digest | None = None
    image: Digest | None = None


class _Manifest(_Schema):
    format: Literal["grizzlycloud-library-v1", "grizzlycloud-library-v2"] = (
        "grizzlycloud-library-v1"
    )
    tree: archive_folders.Tree | None = None
    media: dict[Digest, _File] = Field(default_factory=dict)
    tags: dict[str, _Figure] = Field(default_factory=dict)
    personal_sha256: Digest | None = None
    catalog: dict[Digest, media_catalog.Record] = Field(default_factory=dict)


class Report(BaseModel):
    folders: int = 0
    placements: int = 0
    figures: int = 0
    media: int = 0
    tags: int = 0
    images: int = 0
    conflicts: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


@dataclass
class _Staged:
    folder: Path
    personal: dict[str, Any] = field(default_factory=dict)
    models: dict[str, str] = field(default_factory=dict)
    manifest: _Manifest = field(default_factory=_Manifest)
    info: dict[str, TafInfo] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def store(self, source: BinaryIO) -> str:
        target = self.folder / "upload.part"
        info = stage_taf(source, target)
        self.info[info.id] = info
        target.replace(self.folder / f"{info.id}.taf")
        return info.id

    def image(self, archive: ZipFile, entry: ZipInfo, expected: str, target: str) -> None:
        if entry.file_size > media_catalog.MAX_COVER:
            raise ValueError("Image too large")
        data = read_member(archive, entry)
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError("Image checksum mismatch")
        media_catalog.normalize_image(data, jpeg_only=True)
        (self.folder / target).write_bytes(data)


def _members(archive: ZipFile) -> dict[str, ZipInfo]:
    entries = archive.infolist()
    if len(entries) > MAX_ITEMS or sum(item.file_size for item in entries) > MAX_ARCHIVE:
        raise ValueError("Archive exceeds the import limit")
    result = {}
    for entry in entries:
        name = entry.filename.replace("\\", "/").rstrip("/")
        if (
            not name
            or len(name) > 1024
            or any(p in {"", ".", ".."} for p in name.split("/"))
            or ":" in name
            or entry.flag_bits & 1
            or stat.S_ISLNK(entry.external_attr >> 16)
            or entry.compress_type not in {ZIP_STORED, ZIP_DEFLATED}
            or entry.file_size > MAX_SIZE
        ):
            raise ValueError("Invalid archive entry")
        if entry.is_dir():
            continue
        key = name.casefold()
        if key in result:
            raise ValueError("Ambiguous duplicate archive path")
        result[key] = entry
    return result


def _restore(stage: _Staged, archive: ZipFile, files: dict[str, ZipInfo]) -> None:
    entry = files["manifest.json"]
    if entry.file_size > MAX_MANIFEST:
        raise ValueError("Manifest too large")
    doc = json.loads(read_member(archive, entry))
    if not isinstance(doc, dict) or "format" not in doc:
        raise ValueError("Unknown format")
    manifest = _Manifest.model_validate(doc)
    if (manifest.tree is not None) != (manifest.format == "grizzlycloud-library-v2"):
        raise ValueError("Invalid archive version for folder tree")
    if manifest.tree is not None:
        manifest.tree.check(set(manifest.media))
    if manifest.personal_sha256:
        personal_entry = files["personal.json"]
        if personal_entry.file_size > MAX_PERSONAL:
            raise ValueError("Personal catalog too large")
        data = read_member(archive, personal_entry)
        if hashlib.sha256(data).hexdigest() != manifest.personal_sha256:
            raise ValueError("Personal catalog checksum mismatch")
        personal = json.loads(data)
        if not isinstance(personal, dict):
            raise ValueError("Invalid personal catalog")
        figures.validate_personal(personal)
        stage.personal = personal
    elif "personal.json" in files:
        raise ValueError("Unreferenced personal catalog")
    if not manifest.catalog.keys() <= manifest.media.keys():
        raise ValueError("Metadata without a title")
    for key, item in manifest.media.items():
        timestamp = datetime.fromisoformat(item.created_at)
        if not timestamp.tzinfo:
            raise ValueError("Missing timezone")
        item.created_at = timestamp.astimezone(UTC).isoformat()
        with archive.open(files[f"media/{key}.taf"]) as src:
            if stage.store(cast(BinaryIO, src)) != key:
                raise ValueError("Incorrect file digest")
        record = manifest.catalog.get(key)
        if record:
            if len(record.chapters) != len(timing(stage.folder / f"{key}.taf").starts):
                raise ValueError("Invalid chapter count")
            if record.cover_sha256:
                stage.image(
                    archive, files[f"covers/{key}.jpg"], record.cover_sha256, f"cover-{key}.jpg"
                )
    for key, tag in manifest.tags.items():
        if UID.from_ruid(key).ruid != key or (tag.media_id and tag.media_id not in stage.info):
            raise ValueError("Invalid tag assignment")
        if tag.image:
            stage.image(
                archive, files[f"figures/{tag.image}.jpg"], tag.image, f"tag-{tag.image}.jpg"
            )
    stage.manifest = manifest


def _teddy(stage: _Staged, archive: ZipFile, files: dict[str, ZipInfo]) -> None:
    """Read each sibling, including extensionless cached TAFs. Ignore auth and secrets."""
    mapping: dict[str, str] = {}
    sidecars: dict[str, dict[str, str]] = {}
    flags: dict[str, dict[str, bool]] = {}
    cached: dict[str, str] = {}
    manifest = stage.manifest
    paths = archive_folders.LibraryPaths()
    for name, entry in files.items():
        path = re.search(
            r"(?:^|/)(library/.+\.taf|content/[0-9a-f]{8}/[0-9a-f]{8}(?:\.json|\.taf)?)$", name
        )
        if not path:
            continue
        relative = path[1]
        key = "".join(relative.removeprefix("content/").split(".")[0].split("/"))
        if relative.endswith(".json"):
            if key in sidecars or entry.file_size > 1024 * 1024:
                raise ValueError("Invalid tag metadata")
            item = json.loads(read_member(archive, entry))
            if not isinstance(item, dict):
                raise ValueError("Invalid metadata")
            flags[key] = {
                flag: item[flag]
                for flag in ("live", "nocloud", "claimed")
                if type(item.get(flag)) is bool
            }
            if "nocloud" in item and type(item["nocloud"]) is not bool:
                raise ValueError("Invalid cloud policy")
            sidecars[key] = {
                k: v
                for k, v in item.items()
                if k in {"source", "name", "tonie_model"} and isinstance(v, str)
            }
            continue
        if entry.file_size == 0:
            continue
        if relative in mapping:
            raise ValueError("Ambiguous archive roots")
        with archive.open(entry) as src:
            digest = stage.store(cast(BinaryIO, src))
        mapping[relative] = digest
        if relative.startswith("content/"):
            if key in cached and cached[key] != digest:
                raise ValueError("Conflicting cached audio")
            cached[key] = digest
        title = PurePosixPath(entry.filename.replace("\\", "/")).stem.strip()[:180]
        if relative.startswith("library/"):
            parts = entry.filename.replace("\\", "/").split("/")
            paths.add(digest, parts[-relative.count("/") : -1], stage.warnings)
        if relative.startswith("library/") or digest not in manifest.media:
            manifest.media[digest] = _File(title=title or "Imported", created_at="")
    if paths.tree.folders:
        manifest.tree = paths.tree
        manifest.format = "grizzlycloud-library-v2"
    for key in sorted(sidecars.keys() | cached.keys()):
        fields = sidecars.get(key, {})
        source = fields.get("source", "")
        related = cached.get(key)
        if source:
            clean = source.replace("\\", "/").casefold()
            target = None
            if clean.startswith("lib://"):
                target = mapping.get("library/" + clean[6:].lstrip("/"))
            if not target:
                stage.warnings.append(f"{key}: source unavailable, no external request made")
            related = target or related
            # A claimed original can point to its own downloaded audio. Keep the
            # file in the library without turning its cache into a local override.
            policy = flags.get(key, {})
            if (
                target
                and is_original(key)
                and policy.get("claimed") is True
                and policy.get("nocloud") is False
                and clean
                in {
                    f"lib://by/audioid/{stage.info[target].audio_id}.taf",
                    f"lib://audioid/{stage.info[target].audio_id}.taf",
                }
            ):
                related = None
        model = fields.get("tonie_model", "").strip()
        if model and len(model) <= 128:
            stage.models[key] = model
        manifest.tags[key] = _Figure(
            live=flags.get(key, {}).get("live"),
            claimed=flags.get(key, {}).get("claimed"),
            nocloud=flags.get(key, {}).get("nocloud"),
            name=(fields.get("name") or fields.get("tonie_model") or "")[:120],
            media_id=related,
        )
    stage.personal = archive_figures.read_custom(archive, files, stage.warnings, MAX_PERSONAL)
    if not manifest.media and not manifest.tags and not stage.personal:
        raise ValueError("No matching library content")


def _stage(source: BinaryIO, folder: Path, teddy: bool) -> _Staged:
    stage = _Staged(folder)
    with ZipFile(source) as archive:
        files = _members(archive)
        if teddy:
            _teddy(stage, archive, files)
        else:
            _restore(stage, archive, files)
    return stage


def _save_zip(
    path: Path, manifest: _Manifest, assets: list[tuple[Path, str]], personal: dict[str, Any]
) -> None:
    data = b""
    if any(personal.values()):
        data = json.dumps(personal, separators=(",", ":"), ensure_ascii=False).encode()
        if len(data) > MAX_PERSONAL:
            raise ValueError("Personal catalog exceeds archive limit")
        manifest.personal_sha256 = hashlib.sha256(data).hexdigest()
    raw = manifest.model_dump_json(exclude_none=True).encode()
    if len(raw) > MAX_MANIFEST or len(assets) + 1 + bool(data) > MAX_ITEMS:
        raise ValueError("Library exceeds portable backup size")
    total = len(raw) + len(data)
    with ZipFile(path, "w", compression=ZIP_STORED, allowZip64=True) as archive:
        archive.writestr("manifest.json", raw)
        if data:
            archive.writestr("personal.json", data)
        for src, entry in assets:
            if not src.is_file() or src.is_symlink():
                raise ValueError("Missing or unavailable library file")
            total += src.stat().st_size
            if total > MAX_ARCHIVE:
                raise ValueError("Library exceeds portable backup size")
            key = PurePosixPath(entry).stem
            expected = manifest.catalog[key].cover_sha256 if entry.startswith("covers/") else key
            digest = hashlib.sha256()
            with src.open("rb") as source, archive.open(entry, "w") as target:
                while data := source.read(256 * 1024):
                    digest.update(data)
                    target.write(data)
            if digest.hexdigest() != expected:
                raise ValueError("File checksum mismatch")
    if path.stat().st_size > MAX_ARCHIVE:
        raise ValueError("Archive exceeds import limit")


def _snapshot(folder: Path, assets: dict[str, Path]) -> list[tuple[Path, str]]:
    # Assets are immutable or atomically replaced. Pin their inodes for the ZIP writer.
    result = []
    for number, (name, source) in enumerate(assets.items()):
        if not source.is_file() or source.is_symlink():
            raise ValueError("Unavailable asset")
        link = folder / str(number)
        link.hardlink_to(source)
        result.append((link, name))
    return result


async def backup(service: Service, path: Path) -> None:
    with tempfile.TemporaryDirectory(dir=service.data_dir, prefix="snapshot-") as work:
        await _build(service, path, Path(work))


async def _build(service: Service, path: Path, folder: Path) -> None:
    async with service._write, service._sessions() as session:
        manifest = _Manifest()
        assets: dict[str, Path] = {}
        metadata = await media_catalog.export_catalog(service)
        personal = await figures.export_personal(service)
        for item in await session.scalars(select(_Media)):
            manifest.media[item.id] = _File(title=item.title, created_at=item.created_at)
            if not service._available(item.id, item.size):
                raise ValueError("Missing or truncated audio")
            assets[f"media/{item.id}.taf"] = service._files / f"{item.id}.taf"
            if item.id in metadata:
                details = media_catalog.Record.model_validate(metadata[item.id])
                manifest.catalog[item.id] = details
                if details.cover_sha256:
                    assets[f"covers/{item.id}.jpg"] = media_catalog.cover_path(service, item.id)
        manifest.tree = await archive_folders.export_tree(session, set(manifest.media))
        if manifest.tree is not None:
            manifest.format = "grizzlycloud-library-v2"
        for tag in await session.scalars(select(_Tag)):
            manifest.tags[tag.ruid] = _Figure(
                name=tag.name,
                media_id=tag.media_id,
                image=tag.image_id,
                live=tag.live or None,
                nocloud=tag.nocloud or None,
                claimed=tag.claimed or None,
                shuffle=tag.shuffle or None,
            )
            if tag.live or tag.nocloud or tag.claimed or tag.shuffle:
                manifest.format = "grizzlycloud-library-v2"
                manifest.tree = manifest.tree or archive_folders.Tree()
            if tag.image_id:
                assets[f"figures/{tag.image_id}.jpg"] = service._art / f"{tag.image_id}.jpg"
        try:
            snapshot = await asyncio.to_thread(_snapshot, folder, assets)
        except OSError:
            # FAT and some network shares cannot create links.
            await asyncio.to_thread(
                _save_zip, path, manifest, [(v, k) for k, v in assets.items()], personal
            )
            return
    await asyncio.to_thread(_save_zip, path, manifest, snapshot, personal)


async def merge(service: Service, stage: _Staged, preview: bool) -> Report:
    placed: list[Path] = []
    try:
        return await _merge(service, stage, preview, placed)
    except BaseException:
        # The transaction was rolled back, so no row refers to these files.
        for path in placed:
            path.unlink(missing_ok=True)
        raise


def _place(source: Path, target: Path, placed: list[Path]) -> None:
    # Images are shared by content. Only a file this import created may be removed again.
    if not target.exists():
        placed.append(target)
    source.replace(target)


async def _merge(service: Service, stage: _Staged, preview: bool, placed: list[Path]) -> Report:
    manifest = stage.manifest
    report = Report(warnings=stage.warnings)
    async with service._transaction() as (session, events):
        known = set(await session.scalars(select(_Media.id)))
        existing = {row.ruid: row for row in await session.scalars(select(_Tag))}
        new_ids = manifest.media.keys() - known
        details = set(await session.scalars(select(media_catalog._records.c.id)))
        new_records = (manifest.catalog.keys() & new_ids) - details
        for key, item in manifest.media.items():
            label = f"{item.title} ({key[:12]})"
            if key in known:
                report.conflicts.append(f"{label}: existing title kept")
            if key in manifest.catalog and key not in new_records:
                report.conflicts.append(f"{label}: title details skipped")
                if manifest.catalog[key].cover_sha256:
                    report.conflicts.append(f"{label}: cover skipped")
        new_tags = manifest.tags.keys() - existing.keys()
        all_keys = manifest.tags.keys() | existing.keys()
        for key, row in manifest.tags.items():
            if row.media_id is not None and is_original(key):
                # Restore local originals with the same protection as a manual assignment.
                row.nocloud = True
            previous = existing.get(key)
            if previous:
                report.conflicts.append(f"{key}: existing assignment kept")
                if row.image:
                    report.conflicts.append(f"{key}: tag picture skipped")
                if key in stage.models:
                    report.conflicts.append(f"{key}: figure model skipped")
            if previous and any(
                getattr(previous, flag) != bool(getattr(row, flag))
                for flag in ("live", "nocloud", "claimed", "shuffle")
            ):
                report.conflicts.append(f"{key}: existing tag options kept")
            candidate = key[:8] + "ffffffff"
            if int(key[6], 16) >= 8 and candidate != key and candidate in all_keys:
                report.warnings.append(f"{key}: possible legacy duplicate {candidate}")
        for key in existing.keys() - manifest.tags.keys():
            if (
                int(key[6], 16) >= 8
                and key[8:] != "ffffffff"
                and key[:8] + "ffffffff" in manifest.tags
            ):
                report.warnings.append(f"{key}: possible legacy duplicate {key[:8]}ffffffff")
        plan = await archive_folders.plan_merge(session, manifest.tree)
        report.folders = len(plan.folders)
        report.placements = len(plan.placements)
        report.conflicts.extend(plan.conflicts)
        tree_changed = bool(report.folders or report.placements)
        report.media = len(new_ids)
        report.tags = len(new_tags)
        images = {manifest.tags[k].image for k in new_tags if manifest.tags[k].image}
        covers = {k for k in new_records if manifest.catalog[k].cover_sha256}
        report.images = len(images) + len(covers)
        report.figures = len(stage.models.keys() & new_tags)
        if stage.personal:
            additions, pictures = await figures_store.merge_personal(
                session,
                stage.personal,
                set(manifest.media),
                set(manifest.tags),
                report.conflicts,
                preview=preview,
            )
            report.figures += additions
            report.images += pictures
        if preview or not (new_ids or new_tags or report.figures or tree_changed):
            return report
        now = datetime.now(UTC)
        for key in sorted(new_ids):
            item = manifest.media[key]
            created = datetime.fromisoformat(item.created_at) if item.created_at else now
            if not created.tzinfo:
                raise ValueError("Missing timestamp timezone")
            info = stage.info[key]
            _place(stage.folder / f"{key}.taf", service._files / f"{key}.taf", placed)
            session.add(
                _Media(
                    id=key,
                    title=item.title,
                    audio_id=info.audio_id,
                    size=info.size,
                    chapters=info.chapters,
                    created_at=created.astimezone(UTC).isoformat(),
                )
            )
            if key in covers:
                _place(
                    stage.folder / f"cover-{key}.jpg",
                    media_catalog.cover_path(service, key),
                    placed,
                )
        await session.flush()
        await plan.apply(session)
        if records := [
            {"id": key, "data": manifest.catalog[key].model_dump()} for key in sorted(new_records)
        ]:
            await session.execute(insert(media_catalog._records), records)
        for digest in images:
            _place(stage.folder / f"tag-{digest}.jpg", service._art / f"{digest}.jpg", placed)
        for ruid in sorted(new_tags):
            tag = manifest.tags[ruid]
            session.add(
                _Tag(
                    ruid=ruid,
                    name=tag.name,
                    media_id=tag.media_id,
                    image_id=tag.image,
                    live=bool(tag.live),
                    nocloud=bool(tag.nocloud),
                    claimed=bool(tag.claimed),
                    shuffle=bool(tag.shuffle),
                )
            )
        for ruid in stage.models.keys() & new_tags:
            await figures.set_model(session, ruid, stage.models[ruid])
        events.append(_Event(kind="library.imported", detail=f"{report.media} / {report.tags}"))
    return report


def install(app: FastAPI, service: Service) -> None:
    gate = asyncio.Lock()

    @app.get("/api/backup", tags=["Data"], response_class=FileResponse)
    async def download() -> FileResponse:
        """Library ZIP without credentials, device IDs, settings, cache or playback logs."""
        with tempfile.NamedTemporaryFile(
            dir=service.data_dir, suffix=".zip", delete=False
        ) as handle:
            path = Path(handle.name)
        try:
            async with gate:
                await backup(service, path)
            return FileResponse(
                path,
                filename="grizzlycloud-library.zip",
                media_type="application/zip",
                headers={"Cache-Control": "no-store"},
                background=BackgroundTask(path.unlink, missing_ok=True),
            )
        except (OSError, ValueError) as exc:
            path.unlink(missing_ok=True)
            raise HTTPException(
                409, "Cannot create a complete backup. Check library files and size."
            ) from exc

    async def load(file: UploadFile, preview: bool, teddy: bool) -> Report:
        if file.size and file.size > MAX_ARCHIVE:
            raise HTTPException(413, "Archive exceeds 4 GiB")
        async with gate:
            with tempfile.TemporaryDirectory(dir=service.data_dir, prefix="restore-") as work:
                try:
                    stage = await asyncio.to_thread(_stage, file.file, Path(work), teddy)
                    return await merge(service, stage, preview)
                except (
                    ValueError,
                    TypeError,
                    KeyError,
                    BadZipFile,
                    zlib.error,
                    EOFError,
                    OverflowError,
                    RecursionError,
                ) as exc:
                    raise HTTPException(
                        422, "Unsupported, incomplete or corrupt library ZIP"
                    ) from exc
                except OSError as exc:
                    raise HTTPException(507, "Unable to stage library files") from exc

    @app.post("/api/restore", tags=["Data"])
    async def restore(file: Annotated[UploadFile, File()], preview: bool = True) -> Report:
        """Validate all files, then merge missing titles and tags if preview is false."""
        return await load(file, preview, False)

    @app.post("/api/import/teddycloud", tags=["Data"])
    async def teddycloud(file: Annotated[UploadFile, File()], preview: bool = True) -> Report:
        """Import audio, tag sidecars, custom figures and pictures from an offline ZIP."""
        return await load(file, preview, True)
