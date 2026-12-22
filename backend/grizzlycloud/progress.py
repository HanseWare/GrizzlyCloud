"""Per-account browser progress, deliberately separate from device observations."""

from datetime import UTC, datetime

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from . import media_catalog
from .accounts import Access
from .service import Event, Service, _Base, _Event, _Media


class Progress(_Base):
    __tablename__ = "progress"
    media_id: Mapped[str] = mapped_column(primary_key=True)
    account: Mapped[str] = mapped_column(primary_key=True)
    position_ms: Mapped[int]
    finished: Mapped[bool]
    updated_at: Mapped[str]


class Mark(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    position_ms: int = Field(ge=0, le=2**53 - 1)
    finished: bool


class Resume(Mark):
    updated_at: str


# A slash cannot occur in an administrator name. Never change private positions.
_DEVICE = "/speaker"


class DeviceMark(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    listened: bool


class PlaybackMarks:
    """Pair start and ID in either order. Only committed events can become evidence."""

    _pair = ("playback.started", "playback.audio_id")

    def __init__(self) -> None:
        self._pending: dict[str, Event] = {}

    def clear(self) -> None:
        self._pending.clear()

    def committed(self, event: Event) -> None:
        if event.kind in {"tag.updated", "tag.deleted"}:
            for box, pending in list(self._pending.items()):
                if pending.ruid == event.ruid:
                    del self._pending[box]
        if not event.box:
            return
        if event.kind in {
            "box.seen",
            "tag.valid",
            "tag.invalid",
            "tag.removed",
            "playback.stopped",
        }:
            self._pending.pop(event.box, None)
        elif event.kind in self._pair:
            previous = self._pending.pop(event.box, None)
            if previous and self._paired(previous, event):
                return
            if event.ruid and event.media_id:
                if len(self._pending) >= 1024:
                    self._pending.pop(next(iter(self._pending)))
                self._pending[event.box] = event

    @staticmethod
    def _paired(previous: Event, event: Event | _Event) -> bool:
        elapsed = datetime.fromisoformat(event.at) - datetime.fromisoformat(previous.at)
        return (
            previous.kind != event.kind
            and previous.ruid == event.ruid
            and previous.media_id == event.media_id
            and 0 <= elapsed.total_seconds() <= 30
        )

    async def stage(
        self, session: AsyncSession, events: list[_Event], event: _Event, media: _Media
    ) -> None:
        if event.kind not in self._pair or not event.box:
            return
        previous = self._pending.get(event.box)
        if previous is None or not self._paired(previous, event):
            return
        reported = event.detail if event.kind == "playback.audio_id" else previous.detail
        if reported != str(media.audio_id):
            return
        # A speaker can still be playing a cached file with the same audio ID.
        other = await session.scalar(
            select(_Media.id)
            .where(_Media.audio_id == media.audio_id, _Media.id != media.id)
            .limit(1)
        )
        if other is None:
            await _mark(session, events, media.id, True)


async def device_mark(service: Service, key: str, listened: bool) -> bool:
    async with service._transaction() as (session, events):
        if await session.get(_Media, key) is None:
            return False
        return await _mark(session, events, key, listened)


async def _mark(session: AsyncSession, events: list[_Event], key: str, listened: bool) -> bool:
    row = await session.get(Progress, (key, _DEVICE))
    if listened and not row:
        session.add(
            Progress(
                media_id=key,
                account=_DEVICE,
                finished=True,
                position_ms=0,
                updated_at=datetime.now(UTC).isoformat(),
            )
        )
    elif not listened and row:
        await session.delete(row)
    else:
        return True
    events.append(_Event(kind="library.listened", media_id=key))
    return True


def install(app: FastAPI, service: Service, access: Access) -> None:
    @app.get("/api/progress/device", tags=["Library"])
    async def device_flags() -> dict[str, str]:
        async with service._sessions() as session:
            items = await session.scalars(select(Progress).where(Progress.account == _DEVICE))
            return {item.media_id: item.updated_at for item in items}

    @app.put("/api/media/{media_id}/device-listened", tags=["Library"], status_code=204)
    async def edit_device_flag(media_id: str, mark: DeviceMark) -> None:
        if not await device_mark(service, media_id, mark.listened):
            raise HTTPException(404, "Unknown title")

    def account(request: Request) -> str:
        user = access.user(request)
        if access.accounts and not user:
            raise HTTPException(401)
        return user or ""

    @app.get("/api/progress", tags=["Library"])
    async def positions(request: Request) -> dict[str, Resume]:
        async with service._sessions() as session:
            rows = await session.scalars(
                select(Progress).where(Progress.account == account(request))
            )
            return {row.media_id: Resume.model_validate(row, from_attributes=True) for row in rows}

    @app.put("/api/media/{media_id}/progress", tags=["Library"])
    async def save_position(media_id: str, mark: Mark, request: Request) -> Resume:
        user = account(request)
        media = await service.media(media_id)
        if not media:
            raise HTTPException(404, "Unknown title")
        position = 0 if mark.finished else mark.position_ms
        if position:
            try:
                duration = (await media_catalog.get(service, media)).duration_ms
            except (OSError, ValueError) as error:
                raise HTTPException(409, "Cannot read duration") from error
            if position > duration:
                raise HTTPException(422, "Past the end of the title")
        async with service._write, service._sessions.begin() as session:
            if await session.get(_Media, media_id) is None:
                raise HTTPException(404, "Unknown title")
            value = Resume(
                position_ms=position,
                finished=mark.finished,
                updated_at=datetime.now(UTC).isoformat(),
            )
            if not position and not mark.finished:
                row = await session.get(Progress, (media_id, user))
                if row is not None:
                    await session.delete(row)
            else:
                await session.merge(Progress(media_id=media_id, account=user, **value.model_dump()))
            return value
