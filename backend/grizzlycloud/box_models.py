"""Local speaker appearances. No remote image fetching or changes to device policy."""

import asyncio
import hashlib
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, FastAPI, File, HTTPException, Request, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter, field_validator
from sqlalchemy import (
    JSON,
    Column,
    LargeBinary,
    MetaData,
    String,
    Table,
    delete,
    func,
    select,
    update,
)
from sqlalchemy.dialects.sqlite import insert

from .media_catalog import MAX_COVER, normalize_image
from .service import Service

MAX_FILE = 2 * 1024**2
MAX_ROWS = 1000
MAX_ART = 32 * 1024**2
Source = Literal["community", "custom"]
Key = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$")]
Shift = Annotated[float, Field(strict=True, ge=-1000, le=1000)]
Scale = Annotated[float, Field(strict=True, gt=0, le=20)]
schema = MetaData()
models = Table(
    "speaker_models",
    schema,
    Column("id", String, primary_key=True),
    Column("source", String, nullable=False),
    Column("data", JSON, nullable=False),
    Column("image", LargeBinary),
    Column("digest", String),
)
links = Table(
    "speaker_model_links",
    schema,
    Column("box", String, primary_key=True),
    Column("model", String, nullable=False),
)


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: Key
    name: str = Field(min_length=1, max_length=160)
    img_src: str = Field(default="", max_length=2048)
    crop: tuple[Shift, Shift, Scale] | None = None

    @field_validator("img_src")
    @classmethod
    def validate_source(cls, value: str) -> str:
        # Legacy local HTTP URLs are inert metadata. Do not fetch them or render them as HTML.
        if value:
            parts = urlsplit(value)
            if (
                parts.scheme not in {"http", "https"}
                or not parts.hostname
                or parts.username is not None
                or parts.query
                or parts.fragment
                or "\\" in value
                or any(c.isspace() or ord(c) < 32 for c in value)
            ):
                raise ValueError("Expected a plain image URL without credentials or query")
            _ = parts.port
        return value


class Entry(Model):
    source: Source
    digest: str | None


class Catalog(BaseModel):
    items: list[Entry]
    assignments: dict[str, str]


class Assignment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: Key | None


records = TypeAdapter(Annotated[list[Model], Field(max_length=MAX_ROWS)])


async def _merge(
    service: Service,
    source: Source,
    entries: list[Model],
    action: Literal["import", "create", "edit"],
) -> None:
    submitted = {entry.id for entry in entries}
    if len(submitted) != len(entries):
        raise HTTPException(422, "Duplicate model number")
    async with service._write, service._sessions.begin() as session:
        existing = {
            key: kind for key, kind in await session.execute(select(models.c.id, models.c.source))
        }
        if action == "edit" and not submitted.issubset(existing):
            raise HTTPException(404, "Unknown model")
        if any(
            key in existing and (action == "create" or existing[key] != source) for key in submitted
        ):
            raise HTTPException(409, "Model number already in use")
        if len(submitted.union(existing)) > MAX_ROWS:
            raise HTTPException(422, "Too many models")
        if entries:
            statement = insert(models)
            await session.execute(
                statement.on_conflict_do_update(
                    index_elements=["id"], set_={"data": statement.excluded.data}
                ),
                [
                    {"id": row.id, "source": source, "data": row.model_dump(exclude_none=True)}
                    for row in entries
                ],
            )


def install(app: FastAPI, service: Service) -> None:
    initialized = False

    async def ensure_tables() -> None:
        nonlocal initialized
        if not initialized:
            async with service._write:
                if not initialized:
                    async with service._db.begin() as conn:
                        await conn.run_sync(schema.create_all)
                    initialized = True

    router = APIRouter(
        prefix="/api/box-models", tags=["Speaker models"], dependencies=[Depends(ensure_tables)]
    )

    @router.get("")
    async def catalog() -> Catalog:
        async with service._db.connect() as conn:
            rows = await conn.execute(
                select(models.c.data, models.c.source, models.c.digest).order_by(models.c.id)
            )
            assignments = {box: model for box, model in await conn.execute(select(links))}
        return Catalog(
            items=[Entry(**data, source=source, digest=digest) for data, source, digest in rows],
            assignments=assignments,
        )

    @router.get("/export/{source}", response_class=Response)
    async def export_models(source: Source) -> Response:
        async with service._db.connect() as conn:
            values = await conn.scalars(
                select(models.c.data).where(models.c.source == source).order_by(models.c.id)
            )
        filename = "tonieboxes.json" if source == "community" else "tonieboxes_custom.json"
        return Response(
            records.dump_json(
                [Model.model_validate(row) for row in values], exclude_none=True, indent=2
            ),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @router.post("/import/{source}")
    async def import_models(source: Source, request: Request) -> Catalog:
        raw = bytearray()
        async for part in request.stream():
            if len(raw) + len(part) > MAX_FILE:
                raise HTTPException(413, "File too large")
            raw.extend(part)
        try:
            rows = records.validate_json(bytes(raw).removeprefix(b"\xef\xbb\xbf"))
        except ValueError as exc:
            raise HTTPException(422, "Invalid model catalog") from exc
        await _merge(service, source, rows, "import")
        return await catalog()

    @router.post("", status_code=201)
    async def create_model(body: Model) -> Catalog:
        await _merge(service, "custom", [body], "create")
        return await catalog()

    @router.put("/assignments/{box}")
    async def assign(box: str, body: Assignment) -> Catalog:
        if not any(profile.id == box for profile in await service.boxes.list(service)):
            raise HTTPException(404, "Unknown speaker")
        async with service._write, service._sessions.begin() as session:
            if body.model and not await session.scalar(
                select(models.c.id).where(models.c.id == body.model)
            ):
                raise HTTPException(404, "Unknown model")
            await session.execute(delete(links).where(links.c.box == box))
            if body.model:
                await session.execute(insert(links).values(box=box, model=body.model))
        return await catalog()

    @router.put("/{key}")
    async def edit_model(key: Key, body: Model) -> Catalog:
        if key != body.id:
            raise HTTPException(422, "Cannot change model number")
        await _merge(service, "custom", [body], "edit")
        return await catalog()

    @router.delete("/{key}")
    async def remove_model(key: Key) -> Catalog:
        async with service._write, service._sessions.begin() as session:
            if await session.scalar(select(links.c.box).where(links.c.model == key)):
                raise HTTPException(409, "Model still assigned")
            if not await session.scalar(
                delete(models).where(models.c.id == key).returning(models.c.id)
            ):
                raise HTTPException(404, "Unknown model")
        return await catalog()

    @router.get("/{key}/cover", response_class=Response)
    async def image(key: Key) -> Response:
        async with service._db.connect() as conn:
            raw = await conn.scalar(select(models.c.image).where(models.c.id == key))
        if not raw:
            raise HTTPException(404, "Missing artwork")
        return Response(
            raw,
            media_type="image/jpeg",
            headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
        )

    @router.put("/{key}/cover")
    async def upload(key: Key, file: Annotated[UploadFile, File()]) -> Catalog:
        raw = await file.read(MAX_COVER + 1)
        if len(raw) > MAX_COVER:
            raise HTTPException(413, "Artwork exceeds 8 MiB")
        try:
            data = await asyncio.to_thread(normalize_image, raw)
        except ValueError as exc:
            raise HTTPException(422, "Invalid still image") from exc
        async with service._write, service._sessions.begin() as session:
            size = await session.scalar(
                select(func.sum(func.length(models.c.image))).where(models.c.id != key)
            )
            if (size or 0) + len(data) > MAX_ART:
                raise HTTPException(413, "Artwork limit reached")
            saved = await session.scalar(
                update(models)
                .where(models.c.id == key)
                .values(image=data, digest=hashlib.sha256(data).hexdigest())
                .returning(models.c.id)
            )
            if not saved:
                raise HTTPException(404, "Unknown model")
        return await catalog()

    @router.delete("/{key}/cover")
    async def reset_image(key: Key) -> Catalog:
        async with service._write, service._sessions.begin() as session:
            if not await session.scalar(
                update(models)
                .where(models.c.id == key)
                .values(image=None, digest=None)
                .returning(models.c.id)
            ):
                raise HTTPException(404, "Unknown model")
        return await catalog()

    app.include_router(router)
