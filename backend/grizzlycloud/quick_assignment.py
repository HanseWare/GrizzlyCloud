"""One reusable Flex tag and a time-limited, one-shot discovery assignment."""

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from .boxes import is_original
from .service import Service, _Event, _Media, _Tag


class _Base(DeclarativeBase):
    pass


class Rule(_Base):
    __tablename__ = "quick_assignment"
    id: Mapped[int] = mapped_column(primary_key=True)
    flex: Mapped[str | None]
    next_media: Mapped[str | None]
    until: Mapped[str | None]


class Choice(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    ruid: str | None = Field(default=None, pattern=r"^[a-f0-9]{16}$")
    media_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class FlexChoice(Choice):
    nocloud: bool | None = None


class View(BaseModel):
    flex: str | None = None
    next_media: str | None = None
    until: str | None = None


async def setup(service: Service) -> None:
    async with service._db.begin() as conn:
        await conn.run_sync(_Base.metadata.create_all)
        await conn.exec_driver_sql("""CREATE TRIGGER IF NOT EXISTS clear_flex_tag
        AFTER DELETE ON tags BEGIN
            UPDATE quick_assignment SET flex=NULL WHERE flex=OLD.ruid;
        END""")
        await conn.exec_driver_sql("""CREATE TRIGGER IF NOT EXISTS clear_next_title
        AFTER DELETE ON media BEGIN
            UPDATE quick_assignment SET next_media=NULL, until=NULL WHERE next_media=OLD.id;
        END""")


def view(row: Rule | None) -> View:
    if row is None:
        return View()
    if row.until and datetime.fromisoformat(row.until) > datetime.now(UTC):
        return View(flex=row.flex, next_media=row.next_media, until=row.until)
    return View(flex=row.flex)


async def discover(session: AsyncSession, tag: _Tag, service: Service) -> None:
    """Called under the same writer lock as creation of a new device-observed tag."""
    if is_original(tag.ruid):
        # A blind assignment cannot confirm the replacement of an original figure.
        return
    row = await session.get(Rule, 1)
    if row is None or not view(row).next_media:
        return
    media = await session.get(_Media, row.next_media)
    if media and service._available(media.id, media.size):
        tag.media_id = media.id
        row.next_media = None
        row.until = None


def install(app: FastAPI, service: Service) -> None:
    router = APIRouter(prefix="/api/quick-assignment", tags=["Tags"])

    @router.get("")
    async def current() -> View:
        async with service._sessions() as session:
            return view(await session.get(Rule, 1))

    @router.put("/flex")
    async def flex(body: FlexChoice) -> View:
        """Choose a Flex tag. Assigning audio to an original requires nocloud=true."""
        if body.nocloud is not None and not body.media_id:
            raise HTTPException(422, "Cloud policy requires a title assignment")
        async with service._transaction() as (session, events):
            row = await session.get(Rule, 1) or Rule(id=1)
            session.add(row)
            if body.ruid:
                tag = await session.get(_Tag, body.ruid)
                if tag is None:
                    raise HTTPException(404, "Unknown tag")
                if body.media_id:
                    media = await session.get(_Media, body.media_id)
                    if not media or not service._available(media.id, media.size):
                        raise HTTPException(404, "Unknown title")
                    try:
                        tag.set_assignment(body.media_id, body.nocloud)
                    except ValueError as exc:
                        raise HTTPException(422, str(exc)) from exc
                    events.append(_Event(kind="tag.updated", ruid=tag.ruid))
            elif body.media_id:
                raise HTTPException(422, "Choose a tag first")
            row.flex = body.ruid
            events.append(_Event(kind="assignment.updated"))
            return view(row)

    @router.put("/next")
    async def arm(body: Choice) -> View:
        """Bind the next new non-E00403 tag observed within ten minutes."""
        if body.ruid or "media_id" not in body.model_fields_set:
            raise HTTPException(422, "Specify a title or null to cancel")
        async with service._transaction() as (session, events):
            row = await session.get(Rule, 1) or Rule(id=1)
            session.add(row)
            if body.media_id:
                media = await session.get(_Media, body.media_id)
                if not media or not service._available(media.id, media.size):
                    raise HTTPException(404, "Unknown title")
                if view(row).next_media:
                    raise HTTPException(409, "Cancel the previous assignment first")
                row.until = (datetime.now(UTC) + timedelta(minutes=10)).isoformat()
            else:
                row.until = None
            row.next_media = body.media_id
            events.append(_Event(kind="assignment.updated"))
            return view(row)

    app.include_router(router)
