"""One cancellable local encoding lane and a bounded history for the running server."""

import asyncio
import io
import json
import logging
import math
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from threading import Event
from typing import BinaryIO, Literal
from uuid import uuid4
from weakref import WeakKeyDictionary

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import JSON, Column, MetaData, String, Table, delete, select
from sqlalchemy.dialects.sqlite import insert
from tinytag import TinyTag, TinyTagException
from yarl import URL

from . import encoding_settings
from . import media_catalog as catalog
from .encode import compile_tracks, encode_path, read_chapters
from .media_catalog import Digest, Entry, Record, Title
from .media_radio import LiveRadio, capture
from .service import Media, Service
from .taf import MAX_SIZE, InvalidTaf, timing

FORMATS = {".taf", ".wav", ".mp3", ".flac", ".m4a", ".m4b", ".ogg", ".opus"}
MAX_PENDING = 16
_LOG = logging.getLogger(__name__)


class Playlist(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Title
    media_ids: list[Digest] = Field(min_length=1, max_length=99)
    kind: Literal["playlist", "audiobook"] = "playlist"
    replace_media_id: Digest | None = None
    chapter_titles: list[Title] | None = Field(default=None, min_length=1, max_length=99)

    @model_validator(mode="after")
    def check_chapters(self) -> "Playlist":
        if self.chapter_titles is not None:
            if len(self.chapter_titles) != len(self.media_ids):
                raise ValueError("Provide one title per track")
            if self.replace_media_id:
                raise ValueError("Revisions inherit chapter titles from the original playlist")
        return self


class Radio(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Title
    url: str = Field(min_length=1, max_length=2048, repr=False)
    seconds: int = Field(strict=True, ge=5, le=180)


class Job(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex)
    title: str
    kind: Literal["upload", "playlist", "audiobook", "radio"]
    status: Literal["queued", "running", "completed", "cancelled", "failed"] = "queued"
    progress: int = 0
    error: str | None = None
    media_id: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


_schema = MetaData()
_rows = Table(
    "media_jobs",
    _schema,
    Column("id", String, primary_key=True),
    Column("submitted", String, nullable=False),
    Column("data", JSON, nullable=False),
)
_histories: WeakKeyDictionary[Service, dict[str, Job]] = WeakKeyDictionary()


async def prepare_history(service: Service) -> None:
    history = _histories.setdefault(service, {})
    history.clear()
    async with service._db.begin() as conn:
        await conn.run_sync(_schema.create_all)
        rows = (
            (await conn.execute(select(_rows.c.data).order_by(_rows.c.submitted))).scalars().all()
        )
        for data in rows:
            job = Job.model_validate(data)
            if job.status in {"running", "queued"}:
                job.status = "cancelled"
                job.error = "Interrupted by server restart"
                await conn.execute(
                    _rows.update()
                    .where(_rows.c.id == job.id)
                    .values(data=job.model_dump(mode="json"))
                )
            history[job.id] = job


async def _store(service: Service, job: Job) -> None:
    stmt = insert(_rows).values(
        id=job.id, submitted=job.created_at.isoformat(), data=job.model_dump(mode="json")
    )
    async with service._write, service._db.begin() as conn:
        await conn.execute(
            stmt.on_conflict_do_update(index_elements=["id"], set_={"data": stmt.excluded.data})
        )
        old = select(_rows.c.id).order_by(_rows.c.submitted.desc()).offset(100)
        await conn.execute(delete(_rows).where(_rows.c.id.in_(old)))


class Cancelled(Exception):
    pass


@dataclass
class Work:
    job: Job
    folder: tempfile.TemporaryDirectory[str] = field(
        default_factory=lambda: tempfile.TemporaryDirectory(prefix="grizzlycloud-job-")
    )
    source: Path | None = None
    explicit_title: bool = True
    options: encoding_settings.Encoding = field(default_factory=encoding_settings.Encoding)
    replace_id: str | None = None
    track_ids: list[str] = field(default_factory=list)
    chapter_titles: list[str] | None = None
    station: URL | None = None
    seconds: int = 0
    stop: Event = field(default_factory=Event)
    committing: bool = False

    def check(self) -> None:
        if self.stop.is_set():
            raise Cancelled

    def progress(self, value: int) -> None:
        self.job.progress = max(self.job.progress, value)


def _tags(path: Path, artwork: bool = True) -> tuple[str, str, str, float, bytes | None]:
    try:
        tags = TinyTag.get(path, image=artwork)
    except (TinyTagException, OSError, ValueError, OverflowError):
        return "", "", "", 0, None
    image = None
    art = tags.images.any if artwork else None
    if art:
        try:
            image = catalog.normalize_image(art.data)
        except ValueError:
            pass  # A broken embedded picture must not discard playable audio.
    duration = tags.duration or 0
    return (
        (tags.title or "").strip()[:180],
        (tags.artist or "").strip()[:180],
        (tags.album or "").strip()[:180],
        duration if math.isfinite(duration) else 0,
        image,
    )


def _stage(source: BinaryIO, path: Path) -> None:
    with path.open("xb") as out:
        shutil.copyfileobj(source, out, length=1024**2)
        if out.tell() > MAX_SIZE:
            raise InvalidTaf("Media exceeds 512 MiB")


class _TrackedUpload(io.BufferedReader):
    """Report actual TAF validation progress without reading a second copy."""

    def __init__(self, path: Path, work: Work, report: Callable[[int], None]):
        self.length = max(1, path.stat().st_size)
        self.work = work
        self.report = report
        self.offset = 0
        self.last = -1
        super().__init__(io.FileIO(path, "r"))

    def read(self, size: int | None = -1) -> bytes:
        data = super().read(size)
        self.offset += len(data)
        value = min(98, self.offset * 98 // self.length)
        if value > self.last:
            self.report(value)
            self.last = value
        if not data:
            # stage_taf reads one byte past the declared payload before returning.
            self.work.committing = True
            self.report(99)
        return data


class Jobs:
    def __init__(self, service: Service):
        self.service = service
        self.history = _histories.setdefault(service, {})
        self.radio = LiveRadio()
        self.active: dict[str, Work] = {}
        self.tasks: set[asyncio.Task[None]] = set()
        self.lane = asyncio.Lock()
        self.closed = False

    def reserve(self, job: Job) -> Work:
        if self.closed or len(self.active) >= MAX_PENDING:
            raise OverflowError("Media queue is full")
        work = Work(job, options=encoding_settings.current(self.service))
        self.active[job.id] = work
        return work

    async def upload(self, job: Job, source: BinaryIO, extension: str, explicit_title: bool) -> Job:
        if extension not in FORMATS:
            raise InvalidTaf("Unsupported media format")
        work = self.reserve(job)
        try:
            work.source = Path(work.folder.name) / ("upload" + extension)
            work.explicit_title = explicit_title
            await asyncio.to_thread(_stage, source, work.source)
        except BaseException:
            self._release(work)
            raise
        return await self.start(work)

    async def start(self, work: Work) -> Job:
        try:
            await _store(self.service, work.job)
        except BaseException:
            self._release(work)
            raise
        self.history[work.job.id] = work.job
        for key in list(self.history):
            if len(self.history) <= 100:
                break
            if key not in self.active:
                del self.history[key]
        task = asyncio.create_task(self._run(work))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return work.job.model_copy()

    def cancel(self, key: str) -> Job:
        work = self.active.get(key)
        if work and not work.committing and work.job.status in {"queued", "running"}:
            work.stop.set()
            work.job.status = "cancelled"
        return self.history[key]

    async def shutdown(self) -> None:
        self.closed = True
        self.radio.shutdown()
        for work in self.active.values():
            if not work.committing:
                work.stop.set()
        if self.tasks:
            await asyncio.gather(*self.tasks, return_exceptions=True)

    def _release(self, work: Work) -> None:
        self.active.pop(work.job.id, None)
        work.folder.cleanup()

    async def _run(self, work: Work) -> None:
        job = work.job
        try:
            async with self.lane:
                work.check()
                job.status = "running"
                await self.service.record("job.started", detail=job.title)
                media = await self._process(work)
                job.media_id = media.id
                job.status = "completed"
                job.progress = 100
        except Cancelled:
            job.status = "cancelled"
        except InvalidTaf as exc:
            job.status = "failed"
            job.error = str(exc)
        except Exception as exc:  # noqa: BLE001 - isolate each job and redact diagnostic details.
            # URLs, local paths and embedded tags do not belong in diagnostics.
            _LOG.warning("Media job %s failed (%s)", job.id, type(exc).__name__)
            job.status = "failed"
            job.error = "Unable to process this media"
        finally:
            self._release(work)
        await _store(self.service, job)
        await self.service.record(f"job.{job.status}", detail=job.title)

    async def _process(self, work: Work) -> Media:
        job = work.job
        loop = asyncio.get_running_loop()
        base = 0

        def report(value: int) -> None:
            work.check()
            loop.call_soon_threadsafe(work.progress, base + int(value * (100 - base) / 100))

        root = Path(work.folder.name)
        source = work.source
        result = root / "encoded.taf"
        duration = 0.0
        picture = None
        tracks: list[Media] = []
        record: Record | None = None

        if work.station:
            source = root / "radio.mp3"
            await capture(work.station, work.seconds, source, report, work.options)
            base = 50
            duration = work.seconds
            record = Record(kind="radio", chapters=[Entry(title=job.title)])
        elif work.track_ids:
            for key in work.track_ids:
                item = await self.service.media(key)
                if item is None:
                    raise InvalidTaf("Source media is no longer available")
                tracks.append(item)
            record = Record(
                kind="audiobook" if job.kind == "audiobook" else "playlist",
                chapters=[
                    Entry(
                        title=work.chapter_titles[i] if work.chapter_titles else item.title,
                        media_id=item.id,
                    )
                    for i, item in enumerate(tracks)
                ],
            )
        elif source is not None and source.suffix == ".taf":
            await asyncio.to_thread(timing, source)
            with _TrackedUpload(source, work, report) as upload:
                return await self.service.add_media(upload, job.title)
        elif source is not None:
            preferences = self.service.boxes
            metadata = preferences.import_metadata
            title, artist, album, duration, picture = await asyncio.to_thread(
                _tags, source, preferences.import_artwork
            )
            if not metadata:
                title = artist = album = ""
            if title and not work.explicit_title:
                job.title = title
            record = Record(artist=artist, album=album, chapters=[Entry(title=job.title)])

        if tracks or source is not None:
            async with self.service._encoder:
                work.check()
                with result.open("xb") as output:
                    if tracks:
                        # Distinct chapter labels must not alias an existing collection's metadata.
                        recipe: list[object] = [job.kind, job.title, work.track_ids]
                        if work.chapter_titles:
                            recipe.append(work.chapter_titles)
                        identity = json.dumps(recipe).encode()
                        await asyncio.to_thread(
                            compile_tracks,
                            [m.path for m in tracks],
                            output,
                            identity,
                            report,
                            bitrate=work.options.bitrate,
                        )
                    elif source is not None:
                        marks = (
                            [] if work.station else await asyncio.to_thread(read_chapters, source)
                        )
                        titles = await asyncio.to_thread(
                            encode_path,
                            source,
                            output,
                            report=report,
                            duration=duration,
                            limit_seconds=work.seconds or None,
                            bitrate=work.options.bitrate,
                            marks=marks,
                        )
                        if titles and record:
                            record.chapters = [Entry(title=title) for title in titles]
        work.check()
        previous = await self.service.media(work.replace_id) if work.replace_id else None
        if work.replace_id and not previous:
            raise InvalidTaf("The compilation to revise is no longer available")
        work.check()
        work.committing = True
        work.progress(99)
        with result.open("rb") as stream:
            media = await self.service.add_media(stream, job.title)
        if record:
            await catalog.update(
                self.service, media, initial=record, image=picture, previous=previous
            )
            if previous:
                await catalog.transfer_tags(self.service, previous.id, media.id)
        return media
