"""Inventory and deletion confined to completed files in the private device cache."""

import asyncio
import hashlib
import re
import stat
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel

if TYPE_CHECKING:
    from .service import Media, Service

_FILENAME = re.compile(r"[a-f0-9]{64}\.taf")


@dataclass(frozen=True)
class CacheRoute:
    box: str
    ruid: str
    lifetime: int
    lock: asyncio.Lock


class CacheEntry(BaseModel):
    entry_id: str
    box: str | None
    ruid: str | None
    size: int
    cached_at: datetime
    expires_at: datetime | None
    expired: bool | None


class CacheSummary(BaseModel):
    entries: int
    size: int
    items: list[CacheEntry]


def checked_directory(root: Path) -> Path:
    directory = root / "upstream-cache"
    if directory.is_symlink() or directory.is_junction() or directory.resolve() != directory:
        raise OSError("Untrusted cache directory")
    return directory


def available(root: Path, path: Path, lifetime: int) -> bool:
    """Check the final path again after reacquiring the cache lock for transmission."""
    try:
        if path.parent != checked_directory(root) or not _FILENAME.fullmatch(path.name):
            return False
        info = path.lstat()
        return stat.S_ISREG(info.st_mode) and 0 <= time.time() - info.st_mtime < lifetime
    except OSError:
        return False


def _scan(root: Path, routes: dict[str, CacheRoute], ruid: str | None) -> dict[str, CacheEntry]:
    folder = checked_directory(root)
    if not folder.exists():
        return {}
    files = {}
    now = datetime.now(UTC)
    for path in folder.iterdir():
        if not _FILENAME.fullmatch(path.name):
            continue
        route = routes.get(path.name)
        if ruid and (not route or route.ruid != ruid):
            continue
        try:
            meta = path.lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(meta.st_mode):
            continue
        created = datetime.fromtimestamp(meta.st_mtime, UTC)
        expires = created + timedelta(seconds=route.lifetime) if route else None
        files[path.name] = CacheEntry(
            entry_id=_token(path, meta.st_mtime_ns, meta.st_size),
            box=route.box if route else None,
            ruid=route.ruid if route else None,
            size=meta.st_size,
            cached_at=created,
            expires_at=expires,
            expired=(now >= expires or now < created) if expires else None,
        )
    return files


async def summary(
    root: Path,
    routes: dict[str, CacheRoute],
    ruid: str | None = None,
) -> CacheSummary:
    files = await asyncio.to_thread(_scan, root, routes, ruid)
    items = sorted(files.values(), key=lambda item: item.cached_at, reverse=True)
    return CacheSummary(entries=len(items), size=sum(item.size for item in items), items=items)


async def clear(root: Path, routes: dict[str, CacheRoute], ruid: str | None) -> int:
    entries = await asyncio.to_thread(_scan, root, routes, ruid)
    if any(routes[name].lock.locked() for name in entries if name in routes):
        raise OSError("Busy cache entry")
    # Keep the short deletion pass synchronous with respect to the device event loop.
    count = 0
    for name in entries:
        path = checked_directory(root) / name
        if stat.S_ISREG(path.lstat().st_mode):
            path.unlink()
            count += 1
    return count


def _token(path: Path, modified: int, size: int) -> str:
    return hashlib.sha256(f"{path.name}/{modified}/{size}".encode()).hexdigest()


async def _copy(service: "Service", path: Path, token: str) -> "Media":
    from .taf import BLOCK, _parse_header

    if not _FILENAME.fullmatch(path.name) or checked_directory(service.data_dir) != path.parent:
        raise ValueError("Invalid cache file")
    meta = path.lstat()
    if not stat.S_ISREG(meta.st_mode) or _token(path, meta.st_mtime_ns, meta.st_size) != token:
        raise ValueError("Cache entry changed")
    with path.open("rb") as source:
        header = _parse_header(source.read(BLOCK))
        source.seek(0)
        return await service.add_media(source, f"Audio {header.id}")


async def promote(service: "Service", token: str) -> "Media":
    routes = service.boxes.cache
    entries = await asyncio.to_thread(_scan, service.data_dir, routes, None)
    for name, item in entries.items():
        if item.entry_id == token:
            route = routes.get(name)
            lock = route.lock if route else asyncio.Lock()
            if lock.locked():
                raise OSError("Busy cache entry")
            async with lock:
                return await _copy(service, checked_directory(service.data_dir) / name, token)
    raise LookupError("Unknown cache entry")


def schedule(service: "Service", path: Path, lock: asyncio.Lock) -> None:
    """Promote a completed download independently of the speaker's HTTP response."""
    if not service.cache_to_library:
        return
    try:
        meta = path.lstat()
    except OSError:
        return
    token = _token(path, meta.st_mtime_ns, meta.st_size)

    async def copy() -> None:
        try:
            async with lock:
                if service.cache_to_library:
                    await _copy(service, path, token)
        except (ValueError, OSError):
            await service.record("cache.import_failed")

    job = asyncio.create_task(copy())
    service.cache_jobs.add(job)
    job.add_done_callback(service.cache_jobs.discard)
