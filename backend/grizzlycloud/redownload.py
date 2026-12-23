"""One-shot CC3200 freshness marks bound to one speaker and one tag."""

from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, FastAPI, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.types import Message, Receive, Scope, Send

from .boxes import BoxProfile, _Redownload, in_tag_scope
from .service import Service, _Event, _Media, _Tag
from .uid import UID

Reason = Literal["blocked", "missing", "private", "disabled", "excluded"]


class DownloadStatus(BaseModel):
    box_id: str
    name: str
    source: Literal["local", "cloud"] | None
    pending: bool
    reason: Reason | None


def _denial(service: Service, box: str, tag: _Tag, available: bool) -> Reason | None:
    if not service.boxes.allowed(box):
        return "blocked"
    if tag.media_id is not None:
        return None if available else "missing"
    if tag.nocloud or tag.ruid in service.boxes.private_tags.get(box, set()):
        return "private"
    policy = service.boxes.cloud_policy(box)
    if not policy["content_v2"]:
        return "disabled"
    permitted, _ = service.boxes.cloud_scope.get(box, (set(), False))
    if not in_tag_scope(tag.ruid, permitted, policy["all_tags"]):
        return "excluded"
    return None


async def marks(
    service: Service, box: str, assignments: dict[str, int], *, authenticated_origin: bool
) -> frozenset[str]:
    """Recheck current permissions when the box polls, regardless of earlier approval."""
    async with service._sessions() as session:
        rows = await session.execute(
            select(_Redownload, _Tag)
            .join(_Tag, _Redownload.ruid == _Tag.ruid)
            .where(_Redownload.box == box)
        )
        return frozenset(
            tag.ruid
            for ticket, tag in rows
            if ticket.media_id == tag.media_id
            and (tag.media_id is not None or authenticated_origin)
            and _denial(service, box, tag, tag.ruid in assignments) is None
        )


async def pending(
    service: Service, box: str, ruid: str, media_id: str | None
) -> _Redownload | None:
    async with service._sessions() as session:
        ticket = await session.get(_Redownload, (box, ruid))
        return ticket if ticket is not None and ticket.media_id == media_id else None


class Delivery(Response):
    """Complete only after the actual ASGI response, including its final body, succeeded."""

    def __init__(self, service: Service, ticket: _Redownload, response: Response):
        super().__init__(status_code=response.status_code)
        self.service = service
        self.ticket = ticket
        self.response = response

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        expected = 0
        sent = 0
        finished = False

        async def counted(message: Message) -> None:
            nonlocal expected, sent, finished
            await send(message)
            if message["type"] == "http.response.start" and message["status"] == 200:
                for name, value in message["headers"]:
                    if name.lower() == b"content-length" and value.isdigit():
                        expected = int(value)
            elif message["type"] == "http.response.body":
                sent += len(message.get("body", b""))
                finished = not message.get("more_body", False)

        await self.response(scope, receive, counted)
        if not finished or sent != expected or not sent:
            return

        ticket = self.ticket
        async with self.service._transaction() as (session, events):
            current = await session.get(_Redownload, (ticket.box, ticket.ruid))
            # A cancellation and new request during playback belong to a different transfer.
            if current is not None and current.generation == ticket.generation:
                await session.delete(current)
                events.append(_Event(kind="redownload.sent", box=ticket.box, ruid=ticket.ruid))


async def _tag(service: Service, session: AsyncSession, ruid: str) -> tuple[_Tag, bool]:
    try:
        key = UID.from_ruid(ruid).ruid
    except ValueError as exc:
        raise HTTPException(422, "Invalid ruid") from exc
    tag = await session.get(_Tag, key)
    if tag is None:
        raise HTTPException(404, "Unknown tag")
    media = await session.get(_Media, tag.media_id) if tag.media_id else None
    return tag, media is not None and service._available(media.id, media.size)


def _status(
    service: Service, profile: BoxProfile, tag: _Tag, available: bool, queued: bool
) -> DownloadStatus:
    reason = _denial(service, profile.id, tag, available)
    return DownloadStatus(
        box_id=profile.id,
        name=profile.name,
        source=None if reason else ("local" if tag.media_id is not None else "cloud"),
        pending=queued,
        reason=reason,
    )


def install(app: FastAPI, service: Service) -> None:
    router = APIRouter(prefix="/api/tags/{ruid}/redownloads", tags=["Tags"])

    @router.get("")
    async def choices(ruid: str) -> list[DownloadStatus]:
        """List possible CC3200 transfers and any outstanding requests for this tag."""
        profiles = await service.boxes.list(service)
        async with service._sessions() as session:
            tag, available = await _tag(service, session, ruid)
            boxes = set(
                await session.scalars(select(_Redownload.box).where(_Redownload.ruid == tag.ruid))
            )
        return [_status(service, p, tag, available, p.id in boxes) for p in profiles]

    async def change(ruid: str, box_id: str, queue: bool) -> DownloadStatus:
        profiles = await service.boxes.list(service)
        profile = next((p for p in profiles if p.id == box_id), None)
        if profile is None:
            raise HTTPException(404, "Unknown box")
        async with service._transaction() as (session, events):
            tag, available = await _tag(service, session, ruid)
            current = await session.get(_Redownload, (box_id, tag.ruid))
            result = _status(service, profile, tag, available, queue)
            if queue:
                if result.reason:
                    raise HTTPException(409, result.reason)
                if current is not None and current.media_id == tag.media_id:
                    return result
                await session.merge(
                    _Redownload(
                        box=box_id, ruid=tag.ruid, media_id=tag.media_id, generation=uuid4().hex
                    )
                )
            elif current is not None:
                await session.delete(current)
            else:
                return result
            # An admin action must not update the speaker's last-seen timestamp.
            events.append(
                _Event(
                    kind="redownload.queued" if queue else "redownload.cancelled",
                    ruid=tag.ruid,
                    box=box_id,
                )
            )
            return result

    @router.put("/{box_id}")
    async def request(ruid: str, box_id: str) -> DownloadStatus:
        """Request one fresh V2 delivery. No device push, file deletion or cloud request."""
        return await change(ruid, box_id, True)

    @router.delete("/{box_id}")
    async def cancel(ruid: str, box_id: str) -> DownloadStatus:
        """Cancel future marks and cache bypass. Already delivered marks cannot be recalled."""
        return await change(ruid, box_id, False)

    app.include_router(router)
