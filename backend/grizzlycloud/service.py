"""A single async library shared by the admin and device listeners."""

import asyncio
import stat
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryFile
from typing import BinaryIO, Literal, cast
from uuid import uuid4

from alembic import command
from alembic.config import Config
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import URL, Connection, ForeignKey, delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from .boxes import BoxStore, is_original
from .operations import Monitor
from .taf import stage_taf
from .uid import UID

ONLINE_FOR = timedelta(seconds=90)
HISTORY_LENGTH = 1000


class _Base(DeclarativeBase):
    pass


class _Media(_Base):
    __tablename__ = "media"
    id: Mapped[str] = mapped_column(primary_key=True)
    title: Mapped[str]
    audio_id: Mapped[int]
    size: Mapped[int]
    chapters: Mapped[int]
    created_at: Mapped[str]


class _Tag(_Base):
    __tablename__ = "tags"
    ruid: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    image_id: Mapped[str | None]
    live: Mapped[bool] = mapped_column(default=False)
    nocloud: Mapped[bool] = mapped_column(default=False)
    claimed: Mapped[bool] = mapped_column(default=False)
    shuffle: Mapped[bool] = mapped_column(default=False)
    media_id: Mapped[str | None] = mapped_column(ForeignKey("media.id"))

    def set_assignment(self, media_id: str | None, nocloud: bool | None) -> None:
        """Update source and cloud policy atomically, including on legacy rows."""
        if is_original(self.ruid):
            if media_id is not None and media_id != self.media_id and nocloud is not True:
                raise ValueError("Confirm local playback on an original figure with nocloud=true")
            if media_id is not None and nocloud is False:
                raise ValueError("Unlink the local title before enabling original content")
            # An unlink alone must never expose an old local assignment to the cloud.
            if self.media_id is not None and nocloud is None:
                nocloud = True
        if nocloud is not None:
            self.nocloud = nocloud
        self.media_id = media_id


class _Box(_Base):
    __tablename__ = "boxes"
    id: Mapped[str] = mapped_column(primary_key=True)
    last_seen: Mapped[str]


class _Play(_Base):
    __tablename__ = "plays"
    id: Mapped[int] = mapped_column(primary_key=True)
    box: Mapped[str]
    ruid: Mapped[str | None]
    title: Mapped[str | None]
    started: Mapped[str]
    ended: Mapped[str | None]


class _Event(_Base):
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str]
    ruid: Mapped[str | None]
    box: Mapped[str | None]
    detail: Mapped[str | None]
    at: Mapped[str]
    title: Mapped[str | None]
    media_id: Mapped[str | None]


class MediaInfo(BaseModel):
    id: str
    title: str
    audio_id: int
    size: int
    chapters: int
    created_at: str


class Media(MediaInfo):
    path: Path = Field(exclude=True)


class TagChange(BaseModel):
    live: StrictBool | None = None
    nocloud: StrictBool | None = None
    claimed: StrictBool | None = None
    shuffle: StrictBool | None = None
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str | None = Field(default=None, max_length=120)
    media_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class Tag(BaseModel):
    live: bool = False
    nocloud: bool = False
    claimed: bool = False
    shuffle: bool = False
    uid: str
    ruid: str
    name: str
    media_id: str | None
    image: str | None = None
    source: Literal["local", "original", "unassigned"]
    original_available: bool = Field(
        description="A speaker permits original content, before applying this tag's local settings."
    )

    @classmethod
    def from_record(cls, row: _Tag, boxes: BoxStore) -> "Tag":
        eligible = boxes.original_available(row.ruid)
        return cls(
            source=(
                "local"
                if row.media_id
                else "original"
                if eligible and not row.nocloud
                else "unassigned"
            ),
            original_available=eligible,
            live=row.live,
            claimed=row.claimed,
            shuffle=row.shuffle,
            nocloud=row.nocloud,
            uid=UID.from_ruid(row.ruid).uid,
            ruid=row.ruid,
            name=row.name,
            media_id=row.media_id,
            image=f"/api/tags/{row.ruid}/image?v={row.image_id}" if row.image_id else None,
        )


class Event(BaseModel):
    id: int
    kind: str
    ruid: str | None
    box: str | None
    detail: str | None
    at: str
    title: str | None = None
    media_id: str | None = None


class Box(BaseModel):
    id: str
    last_seen: str
    online: bool


class DeviceEndpoint(BaseModel):
    port: int
    speaker: int
    headphones: int


class State(BaseModel):
    device: DeviceEndpoint | None = None
    media: list[MediaInfo]
    tags: list[Tag]
    events: list[Event]
    boxes: list[Box]


def _upgrade(connection: Connection) -> None:
    config = Config()
    config.attributes["connection"] = connection
    config.set_main_option(
        "script_location", str(Path(__file__).with_name("migrations")).replace("%", "%%")
    )
    command.upgrade(config, "head")


class Service:
    def __init__(self, data_dir: Path):
        self.device: DeviceEndpoint | None = None
        self.data_dir = Path(data_dir).resolve()
        from .integrations import Integrations
        from .progress import PlaybackMarks

        self.boxes = BoxStore()
        self.monitor = Monitor(self.data_dir)
        self.integrations = Integrations(self)
        self._files = self.data_dir / "media"
        self._art = self.data_dir / "figures"
        url = URL.create("sqlite+aiosqlite", database=str(self._files.parent / "library.sqlite3"))
        self._db = create_async_engine(url)
        self._sessions = async_sessionmaker(self._db, expire_on_commit=False)
        self._write = asyncio.Lock()
        self._encoder = asyncio.Lock()
        self.cache_to_library = False
        self.mark_device_listened = False
        self.playback_marks = PlaybackMarks()
        self.picks: dict[tuple[str, str], str] = {}
        self.cache_jobs: set[asyncio.Task[None]] = set()
        self._listeners: set[asyncio.Queue[Event]] = set()

    async def start(self) -> None:
        self.playback_marks.clear()
        self._files.mkdir(parents=True, exist_ok=True)
        self._art.mkdir(parents=True, exist_ok=True)
        async with self._db.begin() as connection:
            await connection.run_sync(_upgrade)
        from . import certificates, figures, folders, media_api, plugins, preferences

        await self.boxes.start(self)
        await figures.setup(self)
        from . import quick_assignment

        await quick_assignment.setup(self)
        await folders.setup(self)
        await plugins.setup(self)
        await certificates.setup(self)
        from . import notifications

        await notifications.setup(self)
        await preferences.setup(self)
        await media_api.setup(self)
        await self.integrations.start()

    async def close(self) -> None:
        from . import figures, media_api

        await figures.shutdown(self)
        await self.integrations.close()
        await media_api.shutdown(self)
        if self.cache_jobs:
            await asyncio.gather(*self.cache_jobs, return_exceptions=True)
        await self.monitor.drain()
        await self._db.dispose()

    @asynccontextmanager
    async def subscribe(self) -> AsyncIterator[asyncio.Queue[Event]]:
        # The admin app refreshes /state on each message. Bound the backlog for slow clients.
        inbox: asyncio.Queue[Event] = asyncio.Queue(maxsize=32)
        self._listeners.add(inbox)
        try:
            yield inbox
        finally:
            self._listeners.remove(inbox)

    @asynccontextmanager
    async def _transaction(self) -> AsyncIterator[tuple[AsyncSession, list[_Event]]]:
        # SQLite has a single writer. Publish only after committing the whole change.
        async with self._write:
            events: list[_Event] = []
            async with self._sessions.begin() as session:
                yield session, events
                if events:
                    now = datetime.now(UTC).isoformat()
                    for event in events:
                        event.at = now
                        if event.kind == "tag.claimed" and event.ruid:
                            tag = await session.get(_Tag, event.ruid)
                            if tag is not None:
                                tag.claimed = True
                        if (
                            event.kind == "playback.audio_id"
                            and event.ruid
                            and event.detail
                            and event.detail.isascii()
                            and event.detail.isdecimal()
                            and len(event.detail) <= 10
                        ):
                            await self._identify(session, event.ruid, int(event.detail))
                        if event.ruid and event.kind.startswith(("playback.", "tag.", "content.")):
                            media = await session.scalar(
                                select(_Media).join(_Tag).where(_Tag.ruid == event.ruid)
                            )
                            if media:
                                event.media_id = media.id
                                event.title = media.title
                                if self.mark_device_listened:
                                    await self.playback_marks.stage(session, events, event, media)
                        if event.box and event.kind in {
                            "playback.started",
                            "playback.stopped",
                            "tag.removed",
                            "tag.invalid",
                            "box.seen",
                        }:
                            await self._track_play(session, event)
                        session.add(event)
                        # Operator actions belong in per-box history without faking a heartbeat.
                        if event.box and event.kind not in {
                            "redownload.queued",
                            "redownload.cancelled",
                        }:
                            await session.merge(_Box(id=event.box, last_seen=now))
                    await session.flush()
                    oldest = events[-1].id - self.boxes.history_length
                    if oldest > 0:
                        await session.execute(delete(_Event).where(_Event.id <= oldest))

            for row in events:
                if row.kind == "cloud.failed":
                    self.monitor.failure()
                message = Event.model_validate(row, from_attributes=True)
                if self.mark_device_listened:
                    self.playback_marks.committed(message)
                for inbox in self._listeners:
                    if inbox.full():
                        inbox.get_nowait()
                    inbox.put_nowait(message)

    @staticmethod
    async def _track_play(session: AsyncSession, event: _Event) -> None:
        if not event.box:
            return
        current = await session.scalar(
            select(_Play)
            .where(_Play.box == event.box, _Play.ended.is_(None))
            .order_by(_Play.id.desc())
            .limit(1)
        )
        if current:
            if event.kind == "tag.removed" and current.ruid and current.ruid != event.ruid:
                return
            if (
                event.kind == "playback.started"
                and current.ruid == event.ruid
                and (
                    datetime.fromisoformat(event.at) - datetime.fromisoformat(current.started)
                ).total_seconds()
                < 2
            ):
                return
            # A new start or boot cannot establish how long the old title played.
            current.ended = (
                event.at if event.kind in {"playback.stopped", "tag.removed"} else current.started
            )
        if event.kind == "playback.started":
            session.add(_Play(box=event.box, ruid=event.ruid, title=event.title, started=event.at))
            cutoff = (datetime.fromisoformat(event.at) - timedelta(days=366)).isoformat()
            await session.execute(delete(_Play).where(_Play.started < cutoff))

    @staticmethod
    async def _identify(
        session: AsyncSession, ruid: str, audio_id: int, checksum: str | None = None
    ) -> None:
        from . import figures

        tag = await session.get(_Tag, ruid)
        if tag and not tag.media_id and 0 <= audio_id < 2**32:
            await figures.observed(session, ruid, audio_id, checksum)

    async def identify(self, ruid: str, audio_id: int, checksum: str) -> None:
        """Store only a validated remote title identifier for local catalog lookup."""
        async with self._write, self._sessions.begin() as session:
            await self._identify(session, UID.from_ruid(ruid).ruid, audio_id, checksum)

    async def record(
        self,
        kind: str,
        *,
        ruid: str | None = None,
        box: str | None = None,
        detail: str | None = None,
    ) -> None:
        if ruid is not None:
            ruid = UID.from_ruid(ruid).ruid
        async with self._transaction() as (_, events):
            events.append(_Event(kind=kind, ruid=ruid, box=box, detail=detail))

    async def observe(self, ruid: str) -> None:
        await self.assign(ruid, TagChange(), observed=True)

    async def assign(self, ruid: str, change: TagChange, *, observed: bool = False) -> Tag:
        key = UID.from_ruid(ruid).ruid
        async with self._transaction() as (session, events):
            row = await session.get(_Tag, key)
            if row is None:
                row = _Tag(
                    ruid=key,
                    name="",
                    media_id=None,
                    live=False,
                    nocloud=False,
                    claimed=False,
                    shuffle=False,
                )
                session.add(row)
                if observed:
                    from .quick_assignment import discover

                    await discover(session, row, self)
                events.append(_Event(kind="tag.discovered", ruid=key))
                if row.media_id:
                    events.append(_Event(kind="tag.updated", ruid=key))

            for flag in ("live", "claimed", "shuffle"):
                value = getattr(change, flag)
                if value is not None:
                    setattr(row, flag, value)
            if change.name is not None:
                row.name = change.name
            if "media_id" in change.model_fields_set:
                if change.media_id is not None and not await session.get(_Media, change.media_id):
                    raise LookupError("Unknown media ID")
                row.set_assignment(change.media_id, change.nocloud)
            elif change.nocloud is not None:
                row.set_assignment(row.media_id, change.nocloud)
            if change.model_fields_set:
                events.append(_Event(kind="tag.updated", ruid=key))
            return Tag.from_record(row, self.boxes)

    async def add_media(self, source: BinaryIO, title: str, extension: str = ".taf") -> Media:
        if extension in {".mp3", ".wav", ".ogg", ".m4a", ".m4b", ".flac", ".opus"}:
            from .encode import encode_audio
            from .encoding_settings import current

            async with self._encoder:
                with TemporaryFile("w+b") as handle:
                    output = cast(BinaryIO, handle)
                    await asyncio.to_thread(
                        encode_audio, source, output, extension, current(self).bitrate
                    )
                    output.seek(0)
                    return await self._import_taf(output, title)
        return await self._import_taf(source, title)

    async def _import_taf(self, source: BinaryIO, title: str) -> Media:
        staging = self._files / f"{uuid4().hex}.part"
        try:
            info = await asyncio.to_thread(stage_taf, source, staging)
            async with self._transaction() as (session, events):
                row = await session.get(_Media, info.id)
                if row is None:
                    row = _Media(
                        id=info.id,
                        title=title,
                        size=info.size,
                        audio_id=info.audio_id,
                        chapters=info.chapters,
                        created_at=datetime.now(UTC).isoformat(),
                    )
                    session.add(row)
                    events.append(_Event(kind="media.added", detail=title))
                path = self._files / f"{info.id}.taf"
                if not self._available(info.id, info.size):
                    staging.replace(path)
                return self._media(row)
        finally:
            staging.unlink(missing_ok=True)

    def _available(self, key: str, size: int) -> bool:
        # Never invalidate a box cache if the local replacement is missing or truncated.
        try:
            meta = (self._files / f"{key}.taf").lstat()
            return stat.S_ISREG(meta.st_mode) and meta.st_size == size
        except OSError:
            return False

    def _media(self, row: _Media) -> Media:
        public = MediaInfo.model_validate(row, from_attributes=True)
        return Media(**public.model_dump(), path=self._files / f"{row.id}.taf")

    async def media(self, media_id: str) -> Media | None:
        async with self._sessions() as session:
            row = await session.get(_Media, media_id)
            return self._media(row) if row and self._available(row.id, row.size) else None

    async def resolve(self, ruid: str) -> Media | None:
        key = UID.from_ruid(ruid).ruid
        async with self._sessions() as session:
            row = await session.scalar(select(_Media).join(_Tag).where(_Tag.ruid == key))
            return self._media(row) if row and self._available(row.id, row.size) else None

    async def random_tags(self) -> frozenset[str]:
        """Tags that need a new download on every sync to receive another title."""
        async with self._sessions() as session:
            return frozenset(await session.scalars(select(_Tag.ruid).where(_Tag.shuffle)))

    async def live_tags(self) -> frozenset[str]:
        async with self._sessions() as session:
            from .quick_assignment import Rule

            flex = await session.scalar(select(Rule.flex))
            return frozenset(
                await session.scalars(
                    select(_Tag.ruid).where(_Tag.live.is_(True) | (_Tag.ruid == flex))
                )
            )

    async def audio_ids(self) -> dict[str, int]:
        async with self._sessions() as session:
            rows = await session.execute(select(_Tag.ruid, _Media).join(_Media))
            return {key: row.audio_id for key, row in rows if self._available(row.id, row.size)}

    async def state(self) -> State:
        threshold = datetime.now(UTC) - self.boxes.online_for
        async with self._sessions() as session:
            media = await session.scalars(select(_Media).order_by(_Media.created_at.desc()))
            tags = await session.scalars(select(_Tag).order_by(_Tag.ruid))
            boxes = await session.scalars(select(_Box).order_by(_Box.last_seen.desc()))
            events = await session.scalars(select(_Event).order_by(_Event.id.desc()).limit(100))
            return State(
                device=self.device,
                media=[MediaInfo.model_validate(m, from_attributes=True) for m in media],
                tags=[Tag.from_record(t, self.boxes) for t in tags],
                boxes=[
                    Box(
                        id=b.id,
                        last_seen=b.last_seen,
                        online=self.boxes.allowed(b.id)
                        and datetime.fromisoformat(b.last_seen) >= threshold,
                    )
                    for b in boxes
                ],
                events=[Event.model_validate(e, from_attributes=True) for e in events],
            )
