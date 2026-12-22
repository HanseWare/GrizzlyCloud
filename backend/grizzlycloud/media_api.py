"""Administration routes for catalog metadata, covers and media compilation."""

import asyncio
from pathlib import Path
from typing import Annotated
from weakref import WeakValueDictionary

from fastapi import FastAPI, File, Form, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse

from . import encoding_settings, playlists
from . import media_catalog as catalog
from .media_catalog import (
    MAX_COVER,
    Changes,
    Details,
    export_catalog,
    import_catalog,
    remove_details,
    validate_catalog,
)
from .media_jobs import Job, Jobs, Playlist, Radio, prepare_history
from .media_radio import station
from .service import Media, Service
from .taf import MAX_SIZE, InvalidTaf

__all__ = [
    "export_catalog",
    "import_catalog",
    "install",
    "remove_details",
    "setup",
    "shutdown",
    "validate_catalog",
]

_active: WeakValueDictionary[int, Jobs] = WeakValueDictionary()


async def setup(service: Service) -> None:
    await catalog.setup(service)
    await encoding_settings.setup(service)
    await prepare_history(service)
    manager = _active.get(id(service))
    if manager and manager.closed:
        manager.closed = False


async def shutdown(service: Service) -> None:
    manager = _active.get(id(service))
    if manager:
        await manager.shutdown()


def install(app: FastAPI, service: Service) -> None:
    manager = _active.get(id(service)) or Jobs(service)
    _active[id(service)] = manager
    manager.radio.install(app, service)
    encoding_settings.install(app, service)
    playlists.install(app, service)

    async def lookup(media_id: str) -> Media:
        media = await service.media(media_id)
        if media is None:
            raise HTTPException(404, "Media not found")
        return media

    @app.get("/api/media/details")
    async def library_metadata() -> dict[str, Details]:
        return await catalog.all_details(service)

    @app.get("/api/media/{media_id}/details")
    async def media_metadata(media_id: str) -> Details:
        try:
            return await catalog.get(service, await lookup(media_id))
        except ValueError as exc:
            raise HTTPException(422, "Invalid media metadata") from exc

    @app.patch("/api/media/{media_id}/details")
    async def edit_metadata(media_id: str, changes: Changes) -> Details:
        try:
            return await catalog.update(service, await lookup(media_id), changes=changes)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.put("/api/media/{media_id}/cover")
    async def upload_cover(media_id: str, file: Annotated[UploadFile, File()]) -> Details:
        media = await lookup(media_id)
        if file.size and file.size > MAX_COVER:
            raise HTTPException(413, "Cover exceeds 8 MiB")
        try:
            data = await file.read(MAX_COVER + 1)
            image = await asyncio.to_thread(catalog.normalize_image, data)
            return await catalog.update(service, media, image=image)
        except ValueError as exc:
            raise HTTPException(422, "Invalid cover image") from exc

    @app.delete("/api/media/{media_id}/cover")
    async def delete_cover(media_id: str) -> Details:
        return await catalog.update(service, await lookup(media_id), remove=True)

    @app.get("/api/media/{media_id}/cover", response_class=FileResponse)
    async def download_cover(media_id: str) -> Response:
        details = await catalog.get(service, await lookup(media_id))
        path = catalog.cover_path(service, media_id)
        if not details.cover_url or path.is_symlink() or not path.is_file():
            raise HTTPException(404, "No cover available")
        return FileResponse(
            path,
            media_type="image/jpeg",
            headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-cache"},
        )

    @app.get("/api/jobs")
    async def list_jobs() -> list[Job]:
        return list(reversed(manager.history.values()))

    @app.get("/api/jobs/{job_id}")
    async def get_job(job_id: str) -> Job:
        if job_id not in manager.history:
            raise HTTPException(404, "Unknown job")
        return manager.history[job_id]

    @app.delete("/api/jobs/{job_id}")
    async def cancel_job(job_id: str) -> Job:
        if job_id not in manager.history:
            raise HTTPException(404, "Unknown job")
        return manager.cancel(job_id)

    @app.post("/api/jobs/upload", status_code=202)
    async def queue_upload(
        file: Annotated[UploadFile, File()],
        title: Annotated[str | None, Form(max_length=180)] = None,
    ) -> Job:
        if file.size and file.size > MAX_SIZE:
            raise HTTPException(413, "Media exceeds 512 MiB")
        name = Path((file.filename or "").replace("\\", "/"))
        requested = (title or "").strip()
        job = Job(title=requested or name.stem.strip()[:180] or "Untitled", kind="upload")
        try:
            return await manager.upload(job, file.file, name.suffix.lower(), bool(requested))
        except OverflowError as exc:
            raise HTTPException(429, str(exc)) from exc
        except InvalidTaf as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/api/jobs/playlist", status_code=202)
    async def queue_playlist(spec: Playlist) -> Job:
        """Create a playable library item, preserving track order and repetitions."""
        if spec.replace_media_id:
            previous = await lookup(spec.replace_media_id)
            if (await catalog.get(service, previous)).kind not in {"playlist", "audiobook"}:
                raise HTTPException(422, "Only existing playlists and audiobooks can be revised")
        for key in set(spec.media_ids):
            await lookup(key)
        try:
            work = manager.reserve(Job(title=spec.title, kind=spec.kind))
        except OverflowError as exc:
            raise HTTPException(429, str(exc)) from exc
        work.track_ids = spec.media_ids
        work.chapter_titles = spec.chapter_titles
        work.replace_id = spec.replace_media_id
        return await manager.start(work)

    @app.post("/api/jobs/radio", status_code=202)
    async def queue_radio(spec: Radio) -> Job:
        """Capture a bounded excerpt from a direct public HTTPS MP3 station."""
        try:
            url = station(spec.url)
            work = manager.reserve(Job(title=spec.title, kind="radio"))
        except InvalidTaf as exc:
            raise HTTPException(422, str(exc)) from exc
        except OverflowError as exc:
            raise HTTPException(429, str(exc)) from exc
        work.station = url
        work.seconds = spec.seconds
        return await manager.start(work)
