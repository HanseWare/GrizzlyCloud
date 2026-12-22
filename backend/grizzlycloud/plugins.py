"""Admin-only catalog of locally supplied, isolated browser extensions."""

import asyncio
import base64
import hashlib
import io
import json
import stat
import zlib
from pathlib import PurePosixPath
from typing import Literal
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from fastapi import APIRouter, FastAPI, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import JSON, select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from .service import Service
from .zip_read import read_member

MAX_PACKAGE = 8 * 1024**2
_TYPES = {
    ".js": "text/javascript",
    ".css": "text/css",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".woff2": "font/woff2",
    ".mp3": "audio/mpeg",
    ".ogg": "audio/ogg",
    ".wav": "audio/wav",
}


class _Base(DeclarativeBase):
    pass


class _Installed(_Base):
    __tablename__ = "browser_extensions"
    id: Mapped[str] = mapped_column(primary_key=True)
    enabled: Mapped[bool]
    manifest: Mapped[dict[str, object]] = mapped_column(JSON)
    package: Mapped[bytes] = mapped_column(deferred=True)


async def setup(service: Service) -> None:
    async with service._db.begin() as conn:
        await conn.run_sync(_Base.metadata.create_all)


class Manifest(BaseModel):
    model_config = ConfigDict(strict=True, str_strip_whitespace=True)
    pluginName: str = Field(min_length=1, max_length=96)
    description: str = Field(default="", max_length=1200)
    author: str = Field(default="", max_length=160)
    version: str = Field(default="", max_length=64)
    standalone: bool = False
    teddyCloudSection: Literal["home", "tonies", "tonieboxes", "settings", "community"] = (
        "community"
    )


class Extension(Manifest):
    id: str
    enabled: bool


class Switch(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    enabled: bool


class Bundle(BaseModel):
    document: str
    assets: dict[str, str]


def read_package(data: bytes, *, launch: bool = False) -> tuple[Extension, Bundle]:
    """Only parse bounded ZIP members. Return data to the UI, never serve executable files."""
    with ZipFile(io.BytesIO(data)) as archive:
        members = archive.infolist()
        if (
            len(data) > MAX_PACKAGE
            or len(members) > 256
            or sum(i.file_size for i in members) > MAX_PACKAGE
        ):
            raise ValueError("Package too large")
        files: dict[str, bytes] = {}
        names: set[str] = set()
        for item in members:
            name = item.filename.rstrip("/")
            if (
                len(name) > 240
                or not name.isprintable()
                or "\\" in name
                or ":" in name
                or any(part in {"", ".", ".."} for part in name.split("/"))
                or name.casefold() in names
                or stat.S_ISLNK(item.external_attr >> 16)
                or item.flag_bits & 1
                or item.compress_type not in {ZIP_STORED, ZIP_DEFLATED}
            ):
                raise ValueError("Unsafe member")
            names.add(name.casefold())
            if not item.is_dir():
                files[name] = read_member(archive, item)
        manifests = [key for key in files if key.split("/")[-1] == "plugin.json"]
        if len(manifests) != 1:
            raise ValueError("Expected one extension")
        key = manifests[0]
        prefix = key[: -len("plugin.json")]
        if (
            len(files[key]) > 65536
            or prefix.count("/") > 1
            or any(not name.startswith(prefix) for name in files)
        ):
            raise ValueError("Invalid package root")
        manifest = Manifest.model_validate(json.loads(files[key]))
        html = files[prefix + "index.html"].decode("utf-8-sig")
        if not html.strip() or len(html) > 1024 * 1024:
            raise ValueError("Invalid entry point")
        assets: dict[str, str] = {}
        if launch:
            for name, content in files.items():
                mime = _TYPES.get(PurePosixPath(name).suffix.lower())
                if mime:
                    assets[name[len(prefix) :]] = f"data:{mime};base64," + base64.b64encode(
                        content
                    ).decode("ascii")
        ext = Extension(**manifest.model_dump(), id=hashlib.sha256(data).hexdigest(), enabled=False)
        return ext, Bundle(document=html, assets=assets)


async def parse(data: bytes, *, launch: bool = False) -> tuple[Extension, Bundle]:
    try:
        return await asyncio.to_thread(read_package, data, launch=launch)
    except (
        ValueError,
        TypeError,
        BadZipFile,
        KeyError,
        EOFError,
        OverflowError,
        RecursionError,
        zlib.error,
        NotImplementedError,
    ) as exc:
        raise HTTPException(422, "Unsupported plugin archive") from exc


def install(app: FastAPI, service: Service) -> None:
    router = APIRouter(prefix="/api/plugins", tags=["Plugins"])

    @router.get("")
    @router.get("/get", include_in_schema=False)
    async def index() -> list[Extension]:
        async with service._sessions() as session:
            items = [
                Extension.model_validate({**item.manifest, "id": item.id, "enabled": item.enabled})
                for item in await session.scalars(select(_Installed))
            ]
        return sorted(items, key=lambda row: row.pluginName.casefold())

    @router.post("")
    async def upload(file: UploadFile, preview: bool = True) -> Extension:
        data = await file.read(MAX_PACKAGE + 1)
        if len(data) > MAX_PACKAGE:
            raise HTTPException(413, "Plugin archive too large")
        result, _ = await parse(data)
        if not preview:
            async with service._write, service._sessions.begin() as session:
                entries = list(await session.scalars(select(_Installed)))
                if len(entries) >= 32 or any(
                    item.id == result.id
                    or str(item.manifest["pluginName"]).casefold() == result.pluginName.casefold()
                    for item in entries
                ):
                    raise HTTPException(409, "Name already installed or limit reached")
                session.add(
                    _Installed(
                        id=result.id,
                        enabled=False,
                        manifest=result.model_dump(exclude={"id", "enabled"}),
                        package=data,
                    )
                )
            await service.record("plugins.updated")
        return result

    @router.get("/{key}/bundle")
    async def run(key: str) -> Bundle:
        async with service._sessions() as session:
            data = await session.scalar(
                select(_Installed.package).where(_Installed.id == key, _Installed.enabled.is_(True))
            )
        if data is None:
            raise HTTPException(404, "Unknown or disabled extension")
        _, payload = await parse(data, launch=True)
        return payload

    @router.put("/{key}", status_code=204)
    async def enable(key: str, change: Switch) -> None:
        async with service._write, service._sessions.begin() as session:
            item = await session.get(_Installed, key)
            if item is None:
                raise HTTPException(404, "Unknown extension")
            item.enabled = change.enabled
        await service.record("plugins.updated")

    @router.delete("/{key}", status_code=204)
    async def uninstall(key: str) -> None:
        async with service._write, service._sessions.begin() as session:
            item = await session.get(_Installed, key)
            if item is None:
                raise HTTPException(404, "Unknown extension")
            await session.delete(item)
        await service.record("plugins.updated")

    app.include_router(router)
