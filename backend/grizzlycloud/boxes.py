"""Per-device configuration and ephemeral telemetry for authenticated connections."""

import asyncio
import logging
import time
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import JSON, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from starlette.background import BackgroundTask
from starlette.responses import Response

from .device_cache import CacheRoute
from .wire import BoxSettings, Event, settings_from_reply

if TYPE_CHECKING:
    from .service import Service

Playback = Literal["idle", "starting", "playing", "stopped", "unknown"]


class _Base(DeclarativeBase):
    pass


class _Profile(_Base):
    __tablename__ = "box_profiles"

    id: Mapped[str] = mapped_column(primary_key=True)
    overrides: Mapped[dict[str, object]] = mapped_column(JSON)


class _Redownload(_Base):
    """Pending CC3200 transfers survive restarts, but are not restored from snapshots."""

    __tablename__ = "box_redownloads"

    box: Mapped[str] = mapped_column(primary_key=True)
    ruid: Mapped[str] = mapped_column(primary_key=True)
    media_id: Mapped[str | None]
    generation: Mapped[str]


def is_original(ruid: str) -> bool:
    """Recognize the E00403 family in canonical, byte-reversed tag IDs."""
    return ruid.endswith("0304e0")


def in_tag_scope(ruid: str, permitted: set[str], all_tags: bool) -> bool:
    return ruid in permitted or (all_tags and is_original(ruid))


class _PrivateTag(_Base):
    """Speaker-scoped evidence only. Never persist the authentication header."""

    __tablename__ = "box_private_tags"

    box: Mapped[str] = mapped_column(primary_key=True)
    ruid: Mapped[str] = mapped_column(primary_key=True)


class _Delivery(_Base):
    __tablename__ = "box_last_delivery"

    id: Mapped[str] = mapped_column(primary_key=True)
    receipt: Mapped[dict[str, object]] = mapped_column(JSON)


KEYS = (
    "enabled",
    "time",
    "content_v1",
    "content_v2",
    "v3_freshness",
    "v3_setup",
    "v3_meta",
    "v3_chapter",
    "v3_ota",
    "claim",
    "freshness",
    "log",
    "ota_check",
    "ota_delivery",
    "cloud_reset",
    "all_tags",
)


class CloudView(BaseModel):
    configured: bool
    explicit_count: int = 0
    private_count: int = 0
    stream_content: bool = False
    limits: dict[str, bool]
    policy: dict[str, bool]


class SyncView(BaseModel):
    pending: bool = True
    sent_at: str | None = None
    source: Literal["local", "cloud", "fallback"] | None = None
    values: BoxSettings | None = None


@dataclass(frozen=True)
class Prepared:
    revision: int
    values: BoxSettings
    source: Literal["local", "cloud", "fallback"]


class ProfileChange(BaseModel):
    """Only supplied keys override listener defaults."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    name: str | None = Field(default=None, max_length=80)
    speaker: int | None = Field(default=None, ge=0, le=3)
    headphones: int | None = Field(default=None, ge=0, le=3)
    skip: bool | None = None
    reverse: bool | None = None
    led: int | None = Field(default=None, ge=0, le=2)
    baby_mode: bool | None = None
    lightring_brightness: int | None = Field(default=None, ge=0, le=100)
    enabled: bool | None = None
    override_cloud: bool | None = None
    override_fields: bool | None = None
    field2: int | None = Field(default=None, ge=0, le=2**32 - 1)
    field6: int | None = Field(default=None, ge=0, le=2**32 - 1)
    cloud: dict[str, bool] | None = None

    @model_validator(mode="after")
    def supplied_values(self) -> "ProfileChange":
        if any(getattr(self, key) is None for key in self.model_fields_set):
            raise ValueError("Omit unchanged fields instead of sending null")
        if self.cloud and set(self.cloud).difference(KEYS):
            raise ValueError("Unknown cloud switch")
        if self.name and not self.name.isprintable():
            raise ValueError("Box name must be printable")
        return self


class _Settings(BaseModel):
    name: str = ""
    speaker: int
    headphones: int
    skip: bool
    reverse: bool
    led: int
    baby_mode: bool = False
    lightring_brightness: int = 100
    enabled: bool = True
    override_cloud: bool = True
    override_fields: bool = False
    field2: int = 7
    field6: int = 1


class BoxProfile(_Settings):
    sync: SyncView
    cloud: CloudView
    id: str
    online: bool
    last_seen: str | None
    ruid: str | None
    playback: Playback
    volume: int | None
    charging: bool | None
    audio_id: int | None
    started_at: str | None = None


class Diagnostics(BaseModel):
    listening: bool = False
    tb2_port: int | None = None
    port: int | None = None
    client_auth_required: bool = True
    connections: int = 0
    authenticated: int = 0
    blocked: int = 0
    http_requests: int = 0
    rtnl_frames: int = 0
    malformed_frames: int = 0
    tls_rejections: int = 0
    last_tls_error: str | None = None
    last_tls_error_at: str | None = None
    rejected_signature: str | None = None
    last_client_signature: str | None = None
    last_tls_version: str | None = None
    last_cipher: str | None = None
    last_authenticated_at: str | None = None
    certificate_expires_at: str | None = None
    cloud_enabled: bool = False


@dataclass
class _Live:
    last: float
    ruid: str | None = None
    playback: Playback = "unknown"
    volume: int | None = None
    charging: bool | None = None
    audio_id: int | None = None
    started_at: str | None = None

    def apply(self, event: Event) -> str | None:
        kind = event.kind
        tag = self.ruid
        if kind == "tag.valid":
            if event.ruid != self.ruid:
                self.ruid, self.playback, self.audio_id = event.ruid, "idle", None
        elif kind == "tag.invalid" or (kind == "tag.removed" and self.ruid == event.ruid):
            self.ruid, self.playback, self.audio_id = None, "idle", None
        elif kind == "playback.starting":
            self.playback = "starting"
        elif kind == "playback.started":
            self.playback = "playing"
            self.started_at = datetime.now(UTC).isoformat(timespec="seconds")
        elif kind == "playback.stopped":
            self.playback = "stopped"
        elif kind == "playback.audio_id" and event.detail:
            self.audio_id = int(event.detail)
        elif kind == "volume.changed" and event.detail:
            self.volume = int(event.detail)
        elif kind in {"charger.on", "charger.off"}:
            self.charging = kind == "charger.on"
        if self.playback != "playing":
            self.started_at = None
        return tag if kind.startswith("playback.") else event.ruid


class BoxStore:
    """One runtime per Service. Keep profile overrides and the last completed settings reply."""

    def __init__(self) -> None:
        self.defaults = BoxSettings()
        self.global_defaults: dict[str, object] = {}
        self.online_for = timedelta(seconds=90)
        self.heartbeat_seconds = 30
        self.history_length = 1000
        self.import_metadata = True
        self.import_artwork = True
        self.cloud_scope: dict[str, tuple[set[str], bool]] = {}
        self.cloud_defaults: dict[str, dict[str, bool]] = {}
        self.cloud_limits: dict[str, dict[str, bool]] = {}
        self._sync: dict[str, SyncView] = {}
        self._revisions: dict[str, int] = {}
        self.cache: dict[str, CacheRoute] = {}
        self.private_tags: dict[str, set[str]] = {}
        self.diagnostics = Diagnostics()
        self._changes: dict[str, ProfileChange] = {}
        self._live: dict[str, _Live] = {}
        self._clients: dict[asyncio.Transport, str] = {}
        self._heartbeats: dict[str, float] = {}

    async def start(self, service: "Service") -> None:
        self._service = service
        async with service._db.begin() as connection:
            await connection.run_sync(_Base.metadata.create_all)
            # All assignment paths must invalidate old requests atomically, including
            # Flex changes, media replacement and tag deletion followed by rediscovery.
            # Speakers compare audio IDs only. If the new title has the ID of the old one,
            # ask every known speaker once for a fresh copy instead of playing the old file.
            await connection.exec_driver_sql("DROP TRIGGER IF EXISTS redownload_tag_changed")
            await connection.exec_driver_sql(
                """CREATE TRIGGER redownload_tag_changed
                AFTER UPDATE OF media_id ON tags WHEN OLD.media_id IS NOT NEW.media_id BEGIN
                    DELETE FROM box_redownloads WHERE ruid = OLD.ruid;
                    INSERT INTO box_redownloads (box, ruid, media_id, generation)
                    SELECT boxes.id, NEW.ruid, NEW.media_id, lower(hex(randomblob(16)))
                    FROM boxes, media AS old, media AS new
                    WHERE old.id = OLD.media_id AND new.id = NEW.media_id
                    AND old.audio_id = new.audio_id;
                END"""
            )
            await connection.exec_driver_sql(
                """CREATE TRIGGER IF NOT EXISTS redownload_tag_deleted
                AFTER DELETE ON tags BEGIN
                    DELETE FROM box_redownloads WHERE ruid = OLD.ruid;
                END"""
            )
        async with service._sessions() as session:
            self.private_tags.clear()
            for item in await session.scalars(select(_PrivateTag)):
                self.private_tags.setdefault(item.box, set()).add(item.ruid)
            rows = await session.scalars(select(_Profile))
            self._changes = {row.id: ProfileChange.model_validate(row.overrides) for row in rows}
            # Startup defaults and upstream policy may have changed. The previous
            # response is historical evidence only, never a new configuration.
            receipts = await session.scalars(select(_Delivery))
            self._sync = {
                entry.id: SyncView.model_validate(entry.receipt | {"pending": True})
                for entry in receipts
            }

    async def protect_tag(self, box: str, ruid: str) -> None:
        private = self.private_tags.setdefault(box, set())
        if ruid in private:
            return
        async with self._service._write:
            if ruid in private:
                return
            async with self._service._sessions.begin() as session:
                await session.merge(_PrivateTag(box=box, ruid=ruid))
            private.add(ruid)

    async def provision(
        self, service: "Service", cert: Path, name: str, settings: BoxSettings
    ) -> str:
        """Create a profile from a public leaf without granting trust or simulating activity."""
        from .service import _Box

        raw = cert.read_bytes()
        leaf = (
            x509.load_pem_x509_certificate(raw)
            if raw.lstrip().startswith(b"-----BEGIN")
            else x509.load_der_x509_certificate(raw)
        )
        try:
            if leaf.extensions.get_extension_for_class(x509.BasicConstraints).value.ca:
                raise ValueError("Select the public speaker leaf, not its issuer")
        except x509.ExtensionNotFound:
            pass
        key = "Box-" + leaf.fingerprint(hashes.SHA256()).hex()[:12]
        # A listener's startup values are defaults, not per-box choices.
        overrides = {
            field: getattr(settings, field)
            for field in ("speaker", "headphones", "skip", "reverse", "led")
            if getattr(settings, field) != getattr(self.defaults, field)
        }
        values = ProfileChange.model_validate({"name": name, **overrides})
        async with service._write:
            async with service._sessions.begin() as session:
                if key in self._changes or await session.get(_Box, key) is not None:
                    return key
                session.add(_Profile(id=key, overrides=values.model_dump(exclude_unset=True)))
            self._changes[key] = values
        return key

    def connected(self, transport: asyncio.Transport, box: str) -> bool:
        peer = transport.get_extra_info("ssl_object")
        info = self.diagnostics
        info.authenticated += 1
        info.last_authenticated_at = datetime.now(UTC).isoformat()
        info.last_tls_version = peer.version()
        cipher = peer.cipher()
        info.last_cipher = cipher[0] if cipher else None
        if not self.allowed(box):
            info.blocked += 1
            return False
        self._clients[transport] = box
        info.connections = len(self._clients)
        return True

    def disconnected(self, transport: asyncio.Transport) -> None:
        self._clients.pop(transport, None)
        self.diagnostics.connections = len(self._clients)

    def allowed(self, box: str) -> bool:
        change = self._changes.get(box)
        return change is None or change.enabled is not False

    def _cloud(self, box: str) -> CloudView:
        limits = {key: self.cloud_limits.get(box, {}).get(key, False) for key in KEYS}
        chosen = self.cloud_defaults.get(box, {}) | (
            self._changes.get(box, ProfileChange()).cloud or {}
        )
        permitted, stream = self.cloud_scope.get(box, (set(), False))
        return CloudView(
            configured=box in self.cloud_limits,
            explicit_count=len(permitted),
            private_count=len(self.private_tags.get(box, ())),
            stream_content=stream,
            limits=limits,
            policy={key: limits[key] and chosen.get(key, False) for key in KEYS},
        )

    def cloud_policy(self, box: str) -> dict[str, bool]:
        policy = self._cloud(box).policy
        if self.allowed(box) and policy["enabled"]:
            return policy
        return dict.fromkeys(KEYS, False)

    def original_available(self, ruid: str) -> bool:
        """Check speaker policies before applying the tag's local assignment and NoCloud flag."""
        if not is_original(ruid):
            return False
        for box, (permitted, _) in self.cloud_scope.items():
            if ruid in self.private_tags.get(box, ()):
                continue
            policy = self.cloud_policy(box)
            if policy["content_v2"] and in_tag_scope(ruid, permitted, policy["all_tags"]):
                return True
        return False

    def pending(self, box: str) -> None:
        self._revisions[box] = self._revisions.get(box, 0) + 1
        self._sync.setdefault(box, SyncView()).pending = True

    def prepare_sync(self, box: str, upstream_reply: bytes | None) -> Prepared:
        generation = self._revisions.setdefault(box, 0)
        if self._settings(box).override_cloud:
            return Prepared(generation, self.settings(box), "local")
        if upstream_reply and self.cloud_policy(box)["freshness"]:
            try:
                return Prepared(generation, settings_from_reply(upstream_reply), "cloud")
            except ValueError:
                pass
        return Prepared(generation, self.settings(box), "fallback")

    def sync_response(self, box: str, sync: Prepared, data: bytes) -> Response:
        async def sent() -> None:
            sent_at = datetime.now(UTC).isoformat()
            async with self._service._write:
                state = SyncView(
                    pending=sync.revision != self._revisions.get(box, 0),
                    sent_at=sent_at,
                    source=sync.source,
                    values=sync.values,
                )
                self._sync[box] = state
                receipt = state.model_dump(mode="json", exclude={"pending"})
                try:
                    async with self._service._sessions.begin() as session:
                        await session.merge(_Delivery(id=box, receipt=receipt))
                except SQLAlchemyError:
                    # The HTTP response has already been sent. Do not log bound parameters.
                    logging.getLogger(__name__).warning("Could not save last settings reply")

        return Response(
            data, media_type="application/octet-stream", background=BackgroundTask(sent)
        )

    def set_defaults(self, values: dict[str, object]) -> None:
        """Invalidate only delivery states affected by changed inherited settings."""
        known = self._sync.keys() | self._changes.keys() | self._revisions.keys()

        def effective(key: str) -> tuple[BoxSettings, bool]:
            return self.settings(key), self._settings(key).override_cloud

        before = {key: effective(key) for key in known}
        self.global_defaults = values
        for key in known:
            if effective(key) != before[key]:
                self.pending(key)

    def _settings(self, box: str) -> _Settings:
        base = _Settings.model_validate(self.defaults, from_attributes=True).model_copy(
            update=self.global_defaults
        )
        if change := self._changes.get(box):
            return base.model_copy(update=change.model_dump(exclude_unset=True, exclude={"cloud"}))
        return base

    def settings(self, box: str) -> BoxSettings:
        profile = self._settings(box)
        local = BoxSettings(
            **profile.model_dump(
                include={"speaker", "headphones", "skip", "reverse", "led", "field2", "field6"}
            )
        )
        return local if profile.override_fields else replace(local, field2=7, field6=1)

    def _current(self, box: str) -> _Live:

        now = time.monotonic()
        previous = self._live.get(box)
        if previous is None or now - previous.last > self.online_for.total_seconds():
            return _Live(now)
        return previous

    def telemetry(self, box: str, event: Event) -> str | None:
        self._live[box] = live = self._current(box)
        live.last = time.monotonic()
        return live.apply(event)

    def boot(self, box: str) -> None:
        self._live.pop(box, None)
        self._heartbeats.pop(box, None)

    def heartbeat_due(self, box: str) -> bool:
        now = time.monotonic()
        if now - self._heartbeats.get(box, float("-inf")) < self.heartbeat_seconds:
            return False
        self._live[box] = self._current(box)
        self._live[box].last = now
        self._heartbeats[box] = now
        return True

    async def list(self, service: "Service") -> list[BoxProfile]:
        from .service import _Box

        async with service._sessions() as session:
            rows = await session.scalars(select(_Box).order_by(_Box.last_seen.desc()))
            observed: dict[str, str | None] = {row.id: row.last_seen for row in rows}
            for prepared in sorted(self._changes.keys() - observed.keys()):
                observed[prepared] = None
            result = []
            for key, seen in observed.items():
                profile = self._settings(key)
                online = bool(
                    seen
                    and profile.enabled
                    and datetime.now(UTC) - datetime.fromisoformat(seen) <= self.online_for
                )
                state = self._current(key) if online else _Live(0)
                result.append(
                    BoxProfile(
                        **profile.model_dump(),
                        id=key,
                        sync=self._sync.get(key, SyncView()),
                        cloud=self._cloud(key),
                        last_seen=seen,
                        online=online,
                        ruid=state.ruid,
                        playback=state.playback,
                        volume=state.volume,
                        charging=state.charging,
                        audio_id=state.audio_id,
                        started_at=state.started_at,
                    )
                )
            return result

    async def update(
        self, service: "Service", box: str, change: ProfileChange, *, reset: bool = False
    ) -> BoxProfile:
        from .service import _Box

        async with service._write:
            async with service._sessions.begin() as session:
                if box not in self._changes and await session.get(_Box, box) is None:
                    raise LookupError("Unknown box")
                old = self._changes.get(box, ProfileChange())
                if reset:
                    # A settings reset must never grant access to a blocked speaker.
                    values: dict[str, object] = {"enabled": False} if old.enabled is False else {}
                    if old.cloud:
                        values["cloud"] = old.cloud
                else:
                    values = old.model_dump(exclude_unset=True) | change.model_dump(
                        exclude_unset=True
                    )
                    if change.cloud is not None:
                        limits = self._cloud(box).limits
                        if any(v and not limits[k] for k, v in change.cloud.items()):
                            raise ValueError(
                                "This cloud action requires explicit upstream configuration"
                            )
                        values["cloud"] = (old.cloud or {}) | change.cloud
                        if change.cloud.get("enabled") is False:
                            values["cloud"] = {
                                **(old.cloud or {}),
                                **change.cloud,
                                "ota_delivery": False,
                                "cloud_reset": False,
                            }
                merged = ProfileChange.model_validate(values)
                await session.merge(_Profile(id=box, overrides=values))
            self._changes[box] = merged
            self.diagnostics.cloud_enabled = self.diagnostics.listening and any(
                self.cloud_policy(key)["enabled"] for key in self.cloud_limits
            )
            if reset or change.model_fields_set - {"name", "baby_mode", "lightring_brightness"}:
                self.pending(box)
            if not self.allowed(box):
                self.boot(box)
                for client, identifier in tuple(self._clients.items()):
                    if identifier == box:
                        client.abort()

        # An admin action must not change the device's last-seen timestamp.
        await service.record("box.updated", detail=box)
        return next(profile for profile in await self.list(service) if profile.id == box)
