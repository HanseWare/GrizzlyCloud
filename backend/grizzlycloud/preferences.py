"""Persistent global defaults and a narrow, read-only view of operator settings."""

import hashlib
import json
from datetime import timedelta
from weakref import WeakKeyDictionary

from fastapi import APIRouter, FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import JSON, Column, Integer, MetaData, Table, select
from sqlalchemy.dialects.sqlite import insert

from . import figures, figures_store
from .service import Service

Value = bool | int
_metadata = MetaData()
_preferences = Table(
    "preferences",
    _metadata,
    Column("id", Integer, primary_key=True),
    Column("values_json", JSON, nullable=False),
)
_operator: WeakKeyDictionary[Service, dict[str, Value]] = WeakKeyDictionary()
_catalog = {"auto_update_hours": "hours", "online_covers": "online"}
_wire = ("speaker", "headphones", "led", "reverse", "skip", "field2", "field6")
_box = (*_wire, "override_cloud", "override_fields", "baby_mode", "lightring_brightness")
_limits = {
    "speaker": (0, 3),
    "headphones": (0, 3),
    "led": (0, 2),
    "lightring_brightness": (0, 100),
    "field2": (0, 2**32 - 1),
    "field6": (0, 2**32 - 1),
    "history_length": (100, 100000),
    "online_seconds": (60, 3600),
    "heartbeat_seconds": (5, 60),
    "auto_update_hours": (0, 168),
}


class Preferences(BaseModel):
    values: dict[str, Value]
    defaults: dict[str, Value]
    facts: dict[str, Value]
    limits: dict[str, tuple[int, int]]
    revision: str


class Changes(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    values: dict[str, Value | None] = Field(min_length=1, max_length=64)
    revision: str | None = Field(default=None, max_length=64)


def configure(
    service: Service,
    *,
    admin_port: int,
    container: bool,
    accounts: bool,
    web: bool,
    device_port: int | None,
) -> None:
    """Expose only the operator facts explicitly listed here."""
    _operator[service] = {
        "admin_port": admin_port,
        "container": container,
        "accounts": accounts,
        "web": web,
        "device_port": device_port or 0,
    }


def set_device_port(service: Service, port: int | None) -> None:
    """Follow a device port that is opened or closed while the app is running."""
    if service in _operator:
        _operator[service]["device_port"] = port or 0


def _defaults(service: Service) -> dict[str, Value]:
    return {
        **{key: getattr(service.boxes.defaults, key) for key in _wire},
        "override_cloud": True,
        "override_fields": False,
        "baby_mode": False,
        "lightring_brightness": 100,
        "online_seconds": 90,
        "heartbeat_seconds": 30,
        "history_length": 1000,
        "import_metadata": True,
        "import_artwork": True,
        "cache_to_library": False,
        "mark_device_listened": False,
        "auto_update_hours": 0,
        "online_covers": False,
    }


def _check(values: dict[str, Value], defaults: dict[str, Value]) -> None:
    for key, value in values.items():
        if key not in defaults or type(value) is not type(defaults[key]):
            raise ValueError(f"Unknown key or incorrect value type for {key}")
        if key in _limits:
            minimum, maximum = _limits[key]
            if not minimum <= value <= maximum:
                raise ValueError(f"{key} must be between {minimum} and {maximum}")
    if values["heartbeat_seconds"] >= values["online_seconds"]:
        raise ValueError("Heartbeat interval must be shorter than online timeout")


def _apply(service: Service, overrides: dict[str, Value]) -> None:
    defaults = _defaults(service)
    values = defaults | overrides
    _check(values, defaults)
    boxes = service.boxes
    boxes.set_defaults({key: overrides[key] for key in _box if key in overrides})
    boxes.online_for = timedelta(seconds=values["online_seconds"])
    boxes.history_length = values["history_length"]
    boxes.heartbeat_seconds = values["heartbeat_seconds"]
    boxes.import_metadata = bool(values["import_metadata"])
    boxes.import_artwork = bool(values["import_artwork"])
    service.cache_to_library = bool(values["cache_to_library"])
    service.mark_device_listened = bool(values["mark_device_listened"])
    if not service.mark_device_listened:
        service.playback_marks.clear()


async def setup(service: Service) -> None:
    async with service._db.begin() as conn:
        await conn.run_sync(_metadata.create_all)
        overrides = await conn.scalar(select(_preferences.c.values_json))
    _apply(service, overrides or {})


async def _saved(service: Service) -> dict[str, Value]:
    async with service._db.connect() as conn:
        overrides = await conn.scalar(select(_preferences.c.values_json))
    config = await figures_store.settings(service)
    return {**(overrides or {}), **{key: config[column] for key, column in _catalog.items()}}


def _view(service: Service, saved: dict[str, Value]) -> Preferences:
    defaults = _defaults(service)
    values = defaults | saved
    info = service.boxes.diagnostics
    facts: dict[str, Value] = {
        **_operator.get(service, {}),
        "listening": info.listening,
        "client_auth_required": info.client_auth_required,
        "cloud_profiles": len(service.boxes.cloud_limits),
        "cloud_enabled": info.cloud_enabled,
    }
    version = hashlib.sha256(json.dumps([defaults, values], sort_keys=True).encode()).hexdigest()
    return Preferences(
        defaults=defaults, values=values, facts=facts, limits=_limits, revision=version
    )


def install(app: FastAPI, service: Service) -> None:
    router = APIRouter(prefix="/api/settings", tags=["General settings"])

    @router.get("")
    async def read() -> Preferences:
        async with service._write:
            return _view(service, await _saved(service))

    @router.put("")
    async def update(body: Changes) -> Preferences:
        """Patch individual keys. A null value restores the current operator default."""
        async with service._write:
            saved = await _saved(service)
            current = _view(service, saved)
            if body.revision is not None and body.revision != current.revision:
                raise HTTPException(409, "Preferences changed. Reload before saving.")
            defaults = current.defaults
            for key, value in body.values.items():
                if key not in defaults:
                    raise HTTPException(422, "Unknown or read-only setting")
                saved[key] = defaults[key] if value is None else value
            try:
                _check(defaults | saved, defaults)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            overrides = {
                key: value
                for key, value in saved.items()
                if key not in _catalog and value != defaults[key]
            }
            catalog = {
                column: saved[key]
                for key, column in _catalog.items()
                if saved[key] != current.values[key]
            }
            async with service._sessions.begin() as session:
                await session.execute(
                    insert(_preferences)
                    .values(id=1, values_json=overrides)
                    .on_conflict_do_update(index_elements=["id"], set_={"values_json": overrides})
                )
                if catalog:
                    await figures_store.bump(session, **catalog)
            _apply(service, overrides)
            result = _view(service, saved)
        if "hours" in catalog:
            await figures._schedule(service)
        if catalog:
            await figures._changed(service)
        if result.revision != current.revision:
            await service.record("settings.updated")
        return result

    app.include_router(router)
