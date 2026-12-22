"""Server-wide settings for new media jobs and local radio playback tickets."""

from typing import Literal
from weakref import WeakKeyDictionary

from fastapi import FastAPI
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import JSON, Column, Integer, MetaData, Table, select
from sqlalchemy.dialects.sqlite import insert

from .service import Service


class Encoding(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    bitrate: Literal[64000, 96000, 124400, 128000] = 124400
    stream_buffer_ms: int = Field(default=4000, ge=0, le=4000)
    stream_restart: bool = False
    sweep_startup_buffer: bool = False
    sweep_delay_ms: int = Field(default=2000, ge=0, le=10000)
    stream_max_mib: int = Field(default=192, ge=1, le=192)
    capture_max_mib: int = Field(default=12, ge=1, le=12)


_schema = MetaData()
_settings = Table(
    "encoding_settings",
    _schema,
    Column("id", Integer, primary_key=True),
    Column("options", JSON, nullable=False),
)
_active: WeakKeyDictionary[Service, Encoding] = WeakKeyDictionary()


async def setup(service: Service) -> None:
    async with service._db.begin() as conn:
        await conn.run_sync(_schema.create_all)
        stored = await conn.scalar(select(_settings.c.options))
    _active[service] = Encoding.model_validate(stored or {})


def current(service: Service) -> Encoding:
    return _active.get(service, Encoding())


def install(app: FastAPI, service: Service) -> None:
    @app.get("/api/encoding", tags=["Library"])
    async def encoding_settings() -> Encoding:
        return current(service)

    @app.put("/api/encoding", tags=["Library"])
    async def save_encoding(options: Encoding) -> Encoding:
        """Replace all encoding preferences. An empty object restores factory settings."""
        statement = insert(_settings).values(id=1, options=options.model_dump())
        async with service._write:
            async with service._db.begin() as conn:
                await conn.execute(
                    statement.on_conflict_do_update(
                        index_elements=["id"], set_={"options": statement.excluded.options}
                    )
                )
            _active[service] = options
        return options
