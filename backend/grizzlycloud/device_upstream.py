"""Filtered freshness and local cache for explicitly permitted speaker content."""

import asyncio
import hashlib
import re
import stat
import time
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import httpx
from fastapi import Request
from sqlalchemy import select

from .device_cache import CacheRoute, checked_directory, schedule
from .device_cloud import Cloud, Relay, Source, UpstreamError, request_headers
from .service import Service, _Tag
from .taf import BLOCK, MAX_SIZE, InvalidTaf, _pages, _parse_header, stage_taf
from .wire import inventory_items, inventory_payload, marked_items


@dataclass
class _Access:
    cache: Path
    lifetime: int
    lock: asyncio.Lock
    refresh: bool = False


@dataclass(frozen=True)
class Cached:
    path: Path
    audio_id: int
    checksum: str


def _cached(access: _Access) -> Cached | None:
    try:
        checked_directory(access.cache.parent.parent)
        info = access.cache.lstat()
        age = time.time() - info.st_mtime
        if not stat.S_ISREG(info.st_mode) or not 0 <= age < access.lifetime:
            return None
        with access.cache.open("rb") as source:
            header = _parse_header(source.read(BLOCK))
            if header.length + BLOCK != info.st_size:
                return None
            # Recheck the audio payload before serving a persisted cache entry.
            digest = hashlib.file_digest(source, lambda: hashlib.sha1(usedforsecurity=False))
            if digest.digest() == header.digest:
                return Cached(access.cache, header.id, header.digest.hex())
    except (OSError, InvalidTaf):
        pass
    return None


def _validate(download: Path, staging: Path) -> tuple[int, str]:
    with download.open("rb") as source:
        info = stage_taf(source, staging)
        source.seek(0)
        header = _parse_header(source.read(BLOCK))
        return info.audio_id, header.digest.hex()


class Upstream(Cloud):
    def __init__(self) -> None:
        super().__init__()
        self.entries: dict[tuple[str, str, int], _Access] = {}

    @classmethod
    def from_env(cls, service: Service) -> "Upstream":
        self = cls()
        self.configure(service)
        service.boxes.cache = {}
        for box, source in self.sources.items():
            if source.stream_content:
                continue
            for ruid in source.permitted:
                for version in (1, 2):
                    self._access(service, box, source, ruid, version)
        return self

    def _access(
        self, service: Service, box: str, source: Source, ruid: str, version: int
    ) -> _Access:
        identity = (box, ruid, version)
        if identity not in self.entries:
            # Keep previous V2 cache files readable but separate V1 system assets.
            key = f"{source.fingerprint} {source.origin} {ruid}"
            if version == 1:
                key += " v1"
            name = hashlib.sha256(key.encode("ascii")).hexdigest() + ".taf"
            entry = _Access(
                service.data_dir / "upstream-cache" / name, source.lifetime, asyncio.Lock()
            )
            self.entries[identity] = entry
            service.boxes.cache[name] = CacheRoute(box, ruid, source.lifetime, entry.lock)
        return self.entries[identity]

    async def updates(
        self, service: Service, request: Request, payload: bytes
    ) -> tuple[frozenset[str], bytes | None]:
        source = self.route(service, request, "freshness")
        if not source:
            return frozenset(), None
        box = request.state.box_id
        policy = service.boxes.cloud_policy(box)
        inventory = inventory_items(payload)
        async with service._sessions() as session:
            local = set(
                await session.scalars(
                    select(_Tag.ruid).where(_Tag.media_id.is_not(None) | _Tag.nocloud.is_(True))
                )
            )
        # The CC3200 response envelope is small, but the upstream request is
        # independent. Send all permitted titles, even those after slot 32.
        entries = {
            key: audio_id
            for key, audio_id in inventory.items()
            if policy["content_v2"] and key not in local and source.allows(key, policy["all_tags"])
        }
        try:
            async with asyncio.timeout(3):
                raw = await self._check(source, request, entries)
                if not self.route(service, request, "freshness"):
                    return frozenset(), None
                updates = marked_items(raw) & entries.keys()
                if not source.stream_content:
                    for key in updates:
                        self._access(service, box, source, key, 2).refresh = True
                return frozenset(updates), raw
        except (OSError, ValueError, httpx.HTTPError, TimeoutError, UpstreamError):
            await service.record("cloud.failed", box=box, detail="freshness")
            return frozenset(), None

    async def _check(self, source: Source, request: Request, entries: dict[str, int]) -> bytes:
        headers = {**request_headers(request), "Content-Type": "application/octet-stream"}
        async with (
            self.client(source) as client,
            client.stream(
                "POST",
                source.origin + "/v1/freshness-check",
                headers=headers,
                content=inventory_payload(entries),
            ) as reply,
        ):
            if (
                reply.status_code != 200
                or reply.headers.get("content-encoding", "identity") != "identity"
            ):
                raise UpstreamError
            response = bytearray()
            async for data in reply.aiter_raw(4096):
                if len(response) + len(data) > 128 * 1024:
                    raise UpstreamError
                response.extend(data)
            return bytes(response)

    async def resolve(
        self, service: Service, request: Request, ruid: str, version: int
    ) -> Cached | Relay | None:
        feature = f"content_v{version}"
        source = await self.title(service, request, feature, ruid)
        if not source:
            return None
        box = request.state.box_id
        if source.stream_content:
            try:
                return await self._download(service, request, source, None, ruid, version)
            except (OSError, httpx.HTTPError, InvalidTaf, TimeoutError, UpstreamError):
                raise UpstreamError from None
        access = self._access(service, box, source, ruid, version)
        async with access.lock, self.capacity:
            cached = await asyncio.to_thread(_cached, access)
            if not await self.title(service, request, feature, ruid):
                return None
            if cached and not access.refresh:
                return cached
            try:
                entry = await self._download(service, request, source, access, ruid, version)
            except (httpx.NetworkError, httpx.TimeoutException, TimeoutError):
                if cached:
                    await service.record("cloud.failed", box=box, ruid=ruid, detail="using cache")
                    return cached
                raise UpstreamError from None
            except (OSError, httpx.HTTPError, InvalidTaf, UpstreamError):
                raise UpstreamError from None
            if isinstance(entry, Cached):
                access.refresh = False
                await service.record("content.cached", box=box, ruid=ruid)
                if version == 2:
                    schedule(service, entry.path, access.lock)
            return entry

    @staticmethod
    def _partial(stack: AsyncExitStack, reply: httpx.Response, requested: str) -> Relay:
        region = reply.headers.get("content-range", "")
        got = re.fullmatch(r"bytes ([0-9]{1,10})-([0-9]{1,10})/([0-9]{1,10})", region)
        sent = re.fullmatch(r"bytes=([0-9]{1,10})-([0-9]{0,10})", requested)
        if not got or not sent:
            raise UpstreamError
        start, end, total = map(int, got.groups())
        length = end - start + 1
        if (
            not 0 <= start <= end < total <= MAX_SIZE
            or start != int(sent[1])
            or end != min(total - 1, int(sent[2]) if sent[2] else total - 1)
            or reply.headers.get("content-length") != str(length)
        ):
            raise UpstreamError
        return Relay(
            stack.pop_all(), reply, length, {"Content-Range": region, "Accept-Ranges": "bytes"}
        )

    async def _stream(
        self,
        service: Service,
        request: Request,
        stack: AsyncExitStack,
        reply: httpx.Response,
        ruid: str,
        version: int,
        length: str | None,
    ) -> Relay:
        """Check the header before committing HTTP 200, then gate the final block."""
        blocks = reply.aiter_raw(BLOCK)
        initial = await anext(blocks, b"")
        header = _parse_header(initial)
        total = BLOCK + header.length
        feature = f"content_v{version}"
        if (length is not None and length != str(total)) or not await self.title(
            service, request, feature, ruid
        ):
            raise UpstreamError

        async def payload() -> AsyncIterator[bytes]:
            box = request.state.box_id
            digest = hashlib.sha1(usedforsecurity=False)
            remaining = header.length
            pages = 0
            last = b""
            try:
                yield initial
                async for block in blocks:
                    if not self.route(service, request, feature) or len(block) > remaining:
                        raise UpstreamError
                    pages = _pages(block, pages)
                    remaining -= len(block)
                    digest.update(block)
                    if remaining:
                        yield block
                    else:
                        last = block
                if remaining or not last or pages < 3 or digest.digest() != header.digest:
                    raise UpstreamError
                if not await self.title(service, request, feature, ruid):
                    raise UpstreamError
            except (OSError, httpx.HTTPError, InvalidTaf, TimeoutError, UpstreamError):
                await service.record("cloud.failed", box=box, ruid=ruid, detail="incomplete stream")
                # HTTP headers are committed. A short response is the only safe signal.
                raise UpstreamError("Incomplete audio stream") from None
            yield last
            if version == 2:
                await service.identify(ruid, header.id, header.digest.hex())
            await service.record(
                "content.response", box=box, ruid=ruid, detail=f"HTTP 200 · {total} B"
            )

        return Relay(stack.pop_all(), reply, total, {"Accept-Ranges": "bytes"}, payload=payload())

    async def _download(
        self,
        service: Service,
        request: Request,
        source: Source,
        access: _Access | None,
        ruid: str,
        version: int,
    ) -> Cached | Relay | None:
        box = request.state.box_id
        if not service.boxes.allowed(box):
            raise UpstreamError
        url = f"{source.origin}/v{version}/content/{ruid}"
        headers = request_headers(request)
        if version == 2:
            headers["Authorization"] = request.headers["authorization"]
        region = request.headers.get("range", "")
        if_range = request.headers.get("if-range", "")
        if re.fullmatch(r"bytes=[0-9]{1,10}-[0-9]{0,10}", region) and (
            not if_range or re.fullmatch("[0-9]{1,10}", if_range)
        ):
            headers["Range"] = region
            if if_range:
                headers["If-Range"] = if_range
        download: Path | None = None
        staging: Path | None = None
        try:
            async with asyncio.timeout(90), AsyncExitStack() as stack:
                if access is None:
                    # In direct mode the slot belongs to the relay through its final byte.
                    await stack.enter_async_context(self.capacity)
                    if not await self.title(service, request, f"content_v{version}", ruid):
                        return None
                client = await stack.enter_async_context(self.client(source, timeout=10))
                reply = await stack.enter_async_context(client.stream("GET", url, headers=headers))
                if reply.status_code in (404, 410):
                    return None
                if reply.headers.get("content-encoding", "identity") != "identity":
                    raise UpstreamError
                if reply.status_code == 206:
                    if not self.route(service, request, f"content_v{version}"):
                        raise UpstreamError
                    return self._partial(stack, reply, headers.get("Range", ""))
                if reply.status_code != 200:
                    raise UpstreamError
                length = reply.headers.get("content-length")
                if length and (
                    not length.isdecimal() or len(length) > 10 or int(length) > MAX_SIZE
                ):
                    raise UpstreamError
                if access is None:
                    return await self._stream(service, request, stack, reply, ruid, version, length)
                directory = checked_directory(access.cache.parent.parent)
                directory.mkdir(mode=0o700, parents=True, exist_ok=True)
                download = directory / f"{uuid4().hex}.download"
                staging = directory / f"{uuid4().hex}.part"
                size = 0
                with download.open("xb") as target:
                    async for chunk in reply.aiter_raw(128 * 1024):
                        size += len(chunk)
                        if size > MAX_SIZE or not self.route(
                            service, request, f"content_v{version}"
                        ):
                            raise UpstreamError
                        await asyncio.to_thread(target.write, chunk)
            audio_id, checksum = await asyncio.to_thread(_validate, download, staging)
            if not self.route(service, request, f"content_v{version}"):
                raise UpstreamError
            staging.replace(access.cache)
            return Cached(access.cache, audio_id, checksum)
        finally:
            if download is not None:
                download.unlink(missing_ok=True)
            if staging is not None:
                staging.unlink(missing_ok=True)
