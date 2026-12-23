"""Management routes for verified speaker profiles and device listener health."""

from fastapi import FastAPI, HTTPException, Request

from . import device_cache, redownload
from .boxes import BoxProfile, Diagnostics, ProfileChange
from .service import MediaInfo, Service
from .uid import UID


def install(app: FastAPI, service: Service) -> None:
    @app.get("/api/boxes", tags=["Devices"])
    async def profiles() -> list[BoxProfile]:
        """Get known speakers, their effective settings and recent RTNL state."""
        return await service.boxes.list(service)

    @app.patch("/api/boxes/{box_id}", tags=["Devices"])
    async def edit(box_id: str, change: ProfileChange) -> BoxProfile:
        """Apply changes on the next freshness check. Access controls apply immediately."""
        try:
            return await service.boxes.update(service, box_id, change)
        except LookupError as error:
            raise HTTPException(404, "Unknown box") from error

        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    @app.post("/api/boxes/{box_id}/sync", tags=["Devices"])
    async def sync(box_id: str) -> BoxProfile:
        """Queue a fresh status for the next speaker poll. There is no server push."""
        if not any(item.id == box_id for item in await service.boxes.list(service)):
            raise HTTPException(404, "Unknown box")
        service.boxes.pending(box_id)
        await service.record("box.updated", detail=box_id)
        return next(item for item in await service.boxes.list(service) if item.id == box_id)

    @app.delete("/api/boxes/{box_id}/overrides", tags=["Devices"])
    async def reset(box_id: str) -> BoxProfile:
        """Restore listener defaults and clear the label. Preserve any access block."""
        try:
            return await service.boxes.update(service, box_id, ProfileChange(), reset=True)
        except LookupError as error:
            raise HTTPException(404, "Unknown box") from error

    @app.get("/api/device/diagnostics", tags=["Devices"])
    async def diagnostics() -> Diagnostics:
        """Read process-local counters. TLS errors are separate from post-authentication access denials."""
        return service.boxes.diagnostics

    def filter_ruid(request: Request, ruid: str | None) -> str | None:
        # Reject misspelled or duplicate filters instead of clearing every title.
        params = request.query_params
        if set(params) - {"ruid"} or len(params.getlist("ruid")) > 1:
            raise HTTPException(422, "Expected at most one ruid")
        try:
            return UID.from_ruid(ruid).ruid if ruid is not None else None
        except ValueError as error:
            raise HTTPException(422, "Invalid ruid") from error

    @app.get("/api/cache", tags=["Devices"])
    async def inventory(request: Request, ruid: str | None = None) -> device_cache.CacheSummary:
        """Only completed upstream cache files. Entries without an active route have no IDs."""
        try:
            return await device_cache.summary(
                service.data_dir, service.boxes.cache, filter_ruid(request, ruid)
            )
        except OSError as error:
            raise HTTPException(409, "Device cache unavailable") from error

    @app.post("/api/cache/{entry_id}/library", tags=["Devices"])
    async def to_library(entry_id: str) -> MediaInfo:
        """Validate a completed cache entry and copy it without changing tag policy."""
        try:
            return await device_cache.promote(service, entry_id)
        except LookupError as exc:
            raise HTTPException(404, "Refresh the cache inventory") from exc
        except (OSError, ValueError) as exc:
            raise HTTPException(409, "Cache item is busy, changed or invalid") from exc

    @app.delete("/api/cache", tags=["Devices"])
    async def remove_cached(request: Request, ruid: str | None = None) -> device_cache.CacheSummary:
        """Remove cached titles only, optionally scoped to a tag. Return the remaining inventory."""
        try:
            count = await device_cache.clear(
                service.data_dir, service.boxes.cache, filter_ruid(request, ruid)
            )
            if count:
                await service.record("cache.cleared", detail=str(count))
            return await device_cache.summary(service.data_dir, service.boxes.cache)
        except OSError as error:
            raise HTTPException(409, "Device cache busy or unavailable") from error

    from . import box_models

    box_models.install(app, service)
    redownload.install(app, service)
