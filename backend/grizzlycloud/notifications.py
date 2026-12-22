"""Private read markers over the durable, retention-bounded activity table."""

from typing import Annotated

from fastapi import APIRouter, FastAPI, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import and_, case, delete, func, or_, select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from .accounts import Access
from .service import Event, Service, _Event


class _Base(DeclarativeBase):
    pass


class _Seen(_Base):
    __tablename__ = "notification_seen"
    owner: Mapped[str] = mapped_column(primary_key=True)
    through: Mapped[int]


class _Exception(_Base):
    """IDs whose read status differs from the owner's cursor."""

    __tablename__ = "notification_overrides"
    event_id: Mapped[int] = mapped_column(primary_key=True)
    owner: Mapped[str] = mapped_column(primary_key=True)


async def setup(service: Service) -> None:
    async with service._db.begin() as conn:
        await conn.run_sync(_Base.metadata.create_all)
        # Reuse the library retention policy even while the reader is offline.
        await conn.exec_driver_sql(
            "CREATE TRIGGER IF NOT EXISTS notification_prune AFTER DELETE ON events "
            "BEGIN DELETE FROM notification_overrides WHERE event_id=OLD.id; END"
        )


class Notice(Event):
    read: bool


class Page(BaseModel):
    latest: int
    next_before: int | None
    items: list[Notice]
    retention: int


class Read(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    read: bool


class Through(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    through: int = Field(ge=1, le=2**53 - 1)


def install(app: FastAPI, service: Service, access: Access) -> None:
    router = APIRouter(prefix="/api/notifications", tags=["Notifications"])

    def owner(request: Request) -> str:
        user = access.user(request)
        if access.accounts and not user:
            raise HTTPException(401)
        return user or ""

    @router.get("")
    async def history(
        request: Request,
        response: Response,
        before: Annotated[int | None, Query(ge=1, le=2**53 - 1)] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
        q: Annotated[str, Query(max_length=128)] = "",
        box: Annotated[str, Query(max_length=128)] = "",
        unread_only: bool = False,
        issues: bool = True,
        boxes: bool = True,
        library: bool = True,
    ) -> Page:
        response.headers["Cache-Control"] = "private, no-store"
        account = owner(request)
        async with service._sessions() as session:
            latest = await session.scalar(select(func.max(_Event.id))) or 0
            seen = await session.get(_Seen, account)
            through = seen.through if seen else 0
            is_read = case(
                (_Exception.event_id.is_not(None), _Event.id > through), else_=_Event.id <= through
            )
            statement = (
                select(_Event, is_read.label("read"))
                .outerjoin(
                    _Exception, and_(_Exception.event_id == _Event.id, _Exception.owner == account)
                )
                .where(_Event.id <= latest)
                .order_by(_Event.id.desc())
                .limit(limit + 1)
            )
            if before is not None:
                statement = statement.where(_Event.id < before)
            if unread_only:
                statement = statement.where(~is_read)
            if box:
                statement = statement.where(_Event.box == box)
            if term := q.strip():
                statement = statement.where(
                    or_(
                        *(
                            column.icontains(term, autoescape=True)
                            for column in (
                                _Event.kind,
                                _Event.box,
                                _Event.ruid,
                                _Event.title,
                                _Event.detail,
                            )
                        )
                    )
                )
            if not (issues and boxes and library):
                problem = or_(
                    *(_Event.kind.contains(s) for s in ("failed", "missing", "invalid", "error"))
                )
                device = or_(
                    *(
                        _Event.kind.startswith(s + ".")
                        for s in ("playback", "box", "tag", "volume", "charger", "freshness")
                    )
                )
                statement = statement.where(case((problem, issues), (device, boxes), else_=library))
            rows = (await session.execute(statement)).all()
            values = [
                Notice(**Event.model_validate(row, from_attributes=True).model_dump(), read=read)
                for row, read in rows[:limit]
            ]
            return Page(
                latest=latest,
                items=values,
                next_before=values[-1].id if len(rows) > limit else None,
                retention=service.boxes.history_length,
            )

    @router.put("/read", status_code=204)
    async def mark_all(request: Request, body: Through) -> None:
        account = owner(request)
        async with service._write, service._sessions.begin() as session:
            latest = await session.scalar(select(func.max(_Event.id))) or 0
            if body.through > latest:
                raise HTTPException(422, "Cursor exceeds current history")
            seen = await session.get(_Seen, account)
            if seen:
                seen.through = max(seen.through, body.through)
            else:
                session.add(_Seen(owner=account, through=body.through))
            # Preserve later per-item choices, including changes from another tab.
            await session.execute(
                delete(_Exception).where(
                    _Exception.owner == account, _Exception.event_id <= body.through
                )
            )

    @router.put("/{event_id}/read", status_code=204)
    async def mark_one(request: Request, event_id: int, body: Read) -> None:
        account = owner(request)
        async with service._write, service._sessions.begin() as session:
            if not 0 < event_id < 2**53 or await session.get(_Event, event_id) is None:
                raise HTTPException(404, "Unknown notification")
            seen = await session.get(_Seen, account)
            normal = bool(seen and event_id <= seen.through)
            override = await session.get(_Exception, (event_id, account))
            if body.read == normal:
                if override:
                    await session.delete(override)
            elif not override:
                session.add(_Exception(event_id=event_id, owner=account))

    app.include_router(router)
