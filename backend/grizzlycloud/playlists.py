"""TAP interchange. Imported paths are lookup keys, never files or network locations."""

import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import PurePosixPath
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from . import folders, media_catalog
from .service import Service, _Media

MAX_TAP = 256 * 1024
Match = Literal["digest", "audio_id", "folder", "title", "missing", "ambiguous", "blocked"]


class Source(BaseModel):
    model_config = ConfigDict(strict=True)
    name: str = Field(default="", max_length=1024)
    filepath: str = Field(min_length=1, max_length=2048)


class Tap(BaseModel):
    model_config = ConfigDict(strict=True)
    type: Literal["tap"]
    name: str = Field(default="", max_length=1024)
    audio_id: int = Field(default=0, ge=0, lt=2**32)
    filepath: str = Field(default="", max_length=2048)
    files: list[Source] = Field(min_length=1, max_length=99)


class Track(BaseModel):
    name: str = ""
    filename: str = ""
    match: Match
    media_id: str | None = None


class Preview(BaseModel):
    name: str
    tracks: list[Track]


def _label(value: str) -> str:
    """Discard URL-like labels, hardware identifiers and credential-shaped metadata."""
    value = value.strip()
    if not value.isprintable() or re.search(
        r"(?i)://|[?&]\w+=|\b(?:token|secret|password|auth|key)\s*[:=]|"
        r"(?<![a-f0-9])(?:[a-f0-9]{2}[:-]){5,7}[a-f0-9]{2}(?![a-f0-9])|"
        r"(?<![a-f0-9])[a-f0-9]{12,}(?![a-f0-9])",
        value,
    ):
        return ""
    return value[:180]


def _key(value: str) -> str:
    return unicodedata.normalize("NFC", value.strip()).casefold()


class Index:
    """Keep ambiguous matches visible, even when two tracks share an audio ID."""

    def __init__(self) -> None:
        self.ids: set[str] = set()
        self.audio: dict[int, list[str]] = defaultdict(list)
        self.titles: dict[str, list[str]] = defaultdict(list)
        self.paths: dict[str, list[str]] = defaultdict(list)

    def add(self, key: str, audio_id: int, title: str, folder: str) -> None:
        self.ids.add(key)
        self.audio[audio_id].append(key)
        self.titles[_key(title)].append(key)
        self.paths[_key(folder + title)].append(key)

    def resolve(self, source: Source) -> Track:
        path = source.filepath
        if path[:6].lower() != "lib://":
            return Track(match="blocked")
        relative = path[6:]
        if (
            not relative.isprintable()
            or any(c in relative for c in "\\:?#@%")
            or any(part in {"", ".", ".."} for part in relative.split("/"))
        ):
            return Track(match="blocked")
        filename = relative.rsplit("/", 1)[-1]
        name = _label(source.name)
        mode: Match
        if digest := re.fullmatch(r"by/sha256/([a-f0-9]{64})\.taf", relative, re.IGNORECASE):
            key = digest[1].lower()
            matches = [key] if key in self.ids else []
            mode = "digest"
        elif audio := re.fullmatch(r"by/audioID/([0-9]{1,10})\.taf", relative, re.IGNORECASE):
            matches = self.audio.get(int(audio[1]), [])
            mode = "audio_id"
        elif not _label(relative) or relative.lower().startswith(("by/audioid/", "by/sha256/")):
            return Track(match="blocked")
        else:
            title = str(PurePosixPath(relative).with_suffix(""))
            matches = self.paths.get(_key(title), []) if "/" in title else []
            mode = "folder"
            if not matches:
                matches = self.titles.get(_key(title.rsplit("/", 1)[-1]), [])
                mode = "title"
        if len(matches) != 1:
            mode = "ambiguous" if matches else "missing"
        return Track(
            name=name,
            filename=_label(filename),
            match=mode,
            media_id=matches[0] if len(matches) == 1 else None,
        )


async def _index(service: Service) -> Index:
    index = Index()
    async with service._sessions() as session:
        tree = await folders._snapshot(session)
        rows = await session.execute(select(_Media.id, _Media.audio_id, _Media.title))
        parents = {item.id: item for item in tree.folders}
        for key, audio_id, title in rows:
            folder = tree.assignments.get(key)
            prefix = ""
            for _ in range(folders.MAX_DEPTH):
                if not folder or folder not in parents:
                    break
                prefix = parents[folder].name + "/" + prefix
                folder = parents[folder].parent_id
            index.add(key, audio_id, title, prefix)
    return index


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON field")
    return result


async def _parse(request: Request) -> Tap:
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > MAX_TAP:
            raise HTTPException(413, "TAP exceeds 256 KiB")
        raw.extend(chunk)
    try:
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)
        return Tap.model_validate(data)
    except (ValueError, RecursionError) as exc:
        # Never reflect the original document in validation diagnostics.
        raise HTTPException(422, "Invalid TAP document") from exc


def install(app: FastAPI, service: Service) -> None:
    @app.post(
        "/api/playlists/tap/preview",
        tags=["Library"],
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {"application/json": {"schema": {"type": "object"}}},
            }
        },
    )
    async def preview_tap(request: Request) -> Preview:
        """Resolve a TAP document against the local library without changing it."""
        tap = await _parse(request)
        index = await _index(service)
        tracks = [index.resolve(source) for source in tap.files]
        unavailable = {
            key
            for key in {track.media_id for track in tracks}
            if key and await service.media(key) is None
        }
        for track in tracks:
            if track.media_id in unavailable:
                track.media_id = None
                track.match = "missing"
        return Preview(name=_label(tap.name), tracks=tracks)

    @app.get("/api/media/{media_id}/tap", tags=["Library"], response_class=Response)
    async def download_tap(media_id: str) -> Response:
        """Export playlist references. Use content digests for colliding audio IDs."""
        item = await service.media(media_id)
        if not item:
            raise HTTPException(404, "Media not found")
        details = await media_catalog.get(service, item)
        if details.kind not in {"playlist", "audiobook"} or len(details.chapters) > 99:
            raise HTTPException(422, "Expected a playlist or audiobook with up to 99 chapters")
        async with service._sessions() as session:
            counts = Counter(await session.scalars(select(_Media.audio_id)))
        files = []
        paths: dict[str, str] = {}
        for chapter in details.chapters:
            key = chapter.media_id
            if not key:
                raise HTTPException(409, "Missing source track")
            if key not in paths:
                source = await service.media(key)
                if not source:
                    raise HTTPException(409, "Missing source track")
                paths[key] = (
                    f"lib://by/audioID/{source.audio_id}.taf"
                    if source.audio_id and counts[source.audio_id] == 1
                    else f"lib://by/sha256/{key}.taf"
                )
            files.append(Source(filepath=paths[key], name=_label(chapter.title)))
        document = Tap(
            type="tap",
            name=_label(item.title),
            filepath=f"lib://by/tapID/{item.id}.taf",
            files=files,
        )
        return Response(
            document.model_dump_json(indent=2),
            media_type="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="{item.id}.tap"',
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "no-store",
            },
        )
