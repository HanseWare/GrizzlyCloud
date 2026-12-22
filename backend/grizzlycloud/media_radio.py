"""Short HTTPS radio captures. Network access is separate from local FFmpeg."""

import asyncio
import ipaddress
import re
import secrets
import socket
import time
from collections.abc import AsyncGenerator, AsyncIterator, Callable
from contextlib import aclosing, asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path

import aiohttp
from aiohttp.abc import ResolveResult
from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.responses import StreamingResponse
from starlette.types import Receive, Scope, Send
from yarl import URL

from .encoding_settings import Encoding, current
from .service import Service
from .taf import InvalidTaf

_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def station(value: str) -> URL:
    """Require one unambiguous HTTPS DNS hostname on the default port."""
    try:
        if not value.isascii() or any(ord(c) < 33 or ord(c) == 127 for c in value) or "\\" in value:
            raise ValueError
        url = URL(value)
        labels = (url.raw_host or "").split(".")
        if (
            url.scheme != "https"
            or url.port != 443
            or url.raw_user is not None
            or url.raw_password is not None
            or url.fragment
            or len(labels) < 2
            or labels[-1] in {"localhost", "local", "internal", "onion"}
            or not all(_LABEL.fullmatch(label) for label in labels)
            or not re.fullmatch(r"[a-z]{2,63}", labels[-1])
        ):
            raise ValueError
        return url
    except (ValueError, UnicodeError) as error:
        raise InvalidTaf("Expected a direct HTTPS radio URL on port 443") from error


class PublicResolver(aiohttp.ThreadedResolver):
    """Check precisely the addresses used by the connector. Never resolve a second time."""

    async def resolve(
        self, host: str, port: int = 0, family: socket.AddressFamily = socket.AF_INET
    ) -> list[ResolveResult]:
        results = await super().resolve(host, port, family)
        for record in results:
            ip = ipaddress.ip_address(record["host"])
            if ip.version != 4 or not ip.is_global or ip.is_multicast or ip.is_reserved:
                raise InvalidTaf("Station must resolve exclusively to public IPv4 addresses")
        return results


def _connector() -> aiohttp.TCPConnector:
    return aiohttp.TCPConnector(
        resolver=PublicResolver(), family=socket.AF_INET, use_dns_cache=False, limit=1
    )


def _frame_length(data: bytes | bytearray, offset: int) -> int:
    """Return the size of one MPEG Layer III frame, or zero for an invalid header."""
    if offset + 4 > len(data) or data[offset] != 255 or data[offset + 1] & 0xE6 != 0xE2:
        return 0
    version = (data[offset + 1] >> 3) & 3
    bitrate, rate = data[offset + 2] >> 4, (data[offset + 2] >> 2) & 3
    if version == 1 or bitrate in (0, 15) or rate == 3:
        return 0
    bitrates = (
        (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320)
        if version == 3
        else (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160)
    )
    hz = (44100, 48000, 32000)[rate] // {0: 4, 2: 2, 3: 1}[version]
    return (144000 if version == 3 else 72000) * bitrates[bitrate] // hz + (
        (data[offset + 2] >> 1) & 1
    )


async def _prefix(body: aiohttp.StreamReader) -> bytes:
    """Start at a verified MP3 frame pair. Drop leading ICY junk and ID3 metadata."""
    data = await body.readexactly(10)
    if data.startswith(b"ID3"):
        size = 0
        for n in data[6:10]:
            size = size * 128 + n
        if size > 65536 or max(data[6:10]) > 127:
            raise InvalidTaf("Station metadata is too large")
        await body.readexactly(size)
        data = b""
    try:
        data += await body.readexactly(4096 - len(data))
    except asyncio.IncompleteReadError as error:
        data += error.partial
    return _sync(data)


def _sync(data: bytes) -> bytes:
    for i in range(len(data) - 4):
        length = _frame_length(data, i)
        if length and _frame_length(data, i + length):
            return data[i:]
    raise InvalidTaf("Station did not return valid MP3 frames")


@asynccontextmanager
async def _audio(url: URL, seconds: int) -> AsyncIterator[tuple[aiohttp.ClientResponse, bytes]]:
    timeout = aiohttp.ClientTimeout(total=seconds + 20, connect=10, sock_read=10)
    try:
        async with (
            aiohttp.ClientSession(
                connector=_connector(),
                trust_env=False,
                auto_decompress=False,
                timeout=timeout,
                cookie_jar=aiohttp.DummyCookieJar(),
            ) as client,
            client.get(
                url,
                allow_redirects=False,
                headers={
                    "Accept": "audio/mpeg",
                    "Accept-Encoding": "identity",
                    "Icy-MetaData": "0",
                },
            ) as response,
        ):
            if (
                response.status != 200
                or response.content_type not in {"audio/mpeg", "audio/mp3"}
                or "icy-metaint" in response.headers
                or response.headers.get("Content-Encoding", "identity") != "identity"
            ):
                raise InvalidTaf("Station must serve MP3 audio directly without redirection")
            async with asyncio.timeout(10):
                first = await _prefix(response.content)
            yield response, first
    except (OSError, aiohttp.ClientError, TimeoutError, asyncio.IncompleteReadError) as error:
        raise InvalidTaf("Could not read the HTTPS radio station") from error


async def _startup(
    response: aiohttp.ClientResponse, first: bytes, options: Encoding, live: bool
) -> bytes:
    """Optionally drop an initial burst and collect complete frames by media time."""
    if options.sweep_startup_buffer and options.sweep_delay_ms:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + options.sweep_delay_ms / 1000
        remaining = 256 * 1024 - len(first)
        while remaining and loop.time() < deadline:
            try:
                async with asyncio.timeout_at(deadline):
                    chunk = await response.content.read(min(remaining, 16384))
            except TimeoutError:
                break
            if not chunk:
                raise InvalidTaf("Stream ended during startup")
            remaining -= len(chunk)
        # Discarded bytes can leave a partial frame. Verify two new MP3 headers.
        first = await _prefix(response.content)

    if not live or not options.stream_buffer_ms:
        return first
    data = bytearray(first)
    offset = 0
    seconds = 0.0
    while seconds * 1000 < options.stream_buffer_ms:
        while offset + 4 <= len(data):
            size = _frame_length(data, offset)
            if not size:
                raise InvalidTaf("Invalid MP3 frame during startup")
            if offset + size > len(data):
                break
            version = (data[offset + 1] >> 3) & 3
            hz = (44100, 48000, 32000)[(data[offset + 2] >> 2) & 3]
            seconds += (2304 if version == 0 else 1152) / hz
            offset += size
        if seconds * 1000 >= options.stream_buffer_ms or len(data) >= 192 * 1024:
            break
        try:
            chunk = await response.content.read(min(16384, 192 * 1024 - len(data)))
        except (aiohttp.ClientConnectionError, aiohttp.ClientPayloadError):
            if not options.stream_restart or not offset:
                raise
            # Emit complete buffered frames before the normal reconnect path.
            break
        if not chunk:
            break
        data.extend(chunk)
    return bytes(data)


async def capture(
    url: URL, seconds: int, target: Path, report: Callable[[int], None], options: Encoding
) -> None:
    """Save complete frames, keeping a single byte and time budget across reconnects."""
    session = Session(url, time.monotonic() + seconds + 20, options)
    try:
        async with (
            asyncio.timeout(seconds + 20),
            aclosing(session.chunks(seconds, report)) as stream,
        ):
            with target.open("xb") as out:
                async for data in stream:
                    out.write(data)
                if not out.tell():
                    raise InvalidTaf("No complete MP3 frames")
    finally:
        session.close()
    report(50)


class LiveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(min_length=1, max_length=2048, repr=False)


class Ticket(BaseModel):
    id: str
    stream_url: str
    expires_in: int


@dataclass
class Session:
    station: URL = field(repr=False)
    expires: float
    options: Encoding = field(default_factory=Encoding)
    started: bool = False
    timer: asyncio.TimerHandle | None = None
    response: aiohttp.ClientResponse | None = None
    stopped: asyncio.Event = field(default_factory=asyncio.Event)

    def close(self) -> None:
        self.stopped.set()
        if self.timer:
            self.timer.cancel()
        if self.response:
            self.response.close()

    async def chunks(
        self, seconds: int = 0, report: Callable[[int], None] | None = None
    ) -> AsyncGenerator[bytes, None]:
        sent = 0
        start: float | None = None
        limit = self.options.stream_max_mib * 1024**2
        if seconds:
            limit = min(self.options.capture_max_mib * 1024**2, 65536 * seconds + 262144)
        burst = self.options.stream_buffer_ms * 65536 // 1000
        for attempt in range(3 if self.options.stream_restart else 1):
            if attempt:
                if report:
                    report(0)
                try:
                    await asyncio.wait_for(self.stopped.wait(), timeout=0.5 * attempt)
                    return
                except TimeoutError:
                    pass
            if self.stopped.is_set() or time.monotonic() >= self.expires:
                return
            # Every attempt uses a new resolver, TLS session and validated MP3 prefix.
            async with _audio(self.station, seconds or 3600) as (response, first):
                self.response = response
                if self.stopped.is_set():
                    return
                async with asyncio.timeout(20):
                    data = await _startup(response, first, self.options, not seconds)
                if start is None:
                    start = time.monotonic()
                    if seconds:
                        self.expires = min(self.expires, start + seconds)
                while not self.stopped.is_set():
                    now = time.monotonic()
                    if now >= self.expires or sent >= limit:
                        return
                    if report and seconds:
                        report(min(49, int((now - start) * 50 / seconds)))
                    # Do not reset pacing or the remaining size when reconnecting.
                    delay = (sent - burst) / 65536 - (now - start)
                    if not seconds and delay > 0:
                        try:
                            await asyncio.wait_for(self.stopped.wait(), timeout=delay)
                            return
                        except TimeoutError:
                            pass
                    end = 0
                    while end + 4 <= len(data):
                        size = _frame_length(data, end)
                        if not size:
                            raise InvalidTaf("Malformed radio stream")
                        if end + size > len(data) or sent + end + size > limit:
                            break
                        end += size
                    if end:
                        sent += end
                        yield data[:end]
                        data = data[end:]
                    if len(data) > limit - sent or sent >= limit or self.stopped.is_set():
                        return
                    try:
                        async with asyncio.timeout(0.5 if seconds else None):
                            chunk = await response.content.read(16384)
                    except (aiohttp.ClientConnectionError, aiohttp.ClientPayloadError):
                        if not self.options.stream_restart:
                            raise
                        break
                    except TimeoutError:
                        if seconds:
                            continue
                        break
                    if not chunk:
                        # A finite response is complete. Repeating it would duplicate audio.
                        if response.content_length is not None:
                            return
                        break
                    data += chunk
            self.response = None


async def _prepend(first: bytes, rest: AsyncIterator[bytes]) -> AsyncIterator[bytes]:
    yield first
    try:
        async for data in rest:
            yield data
    except InvalidTaf:
        # Headers have already been sent. Terminate cleanly on a failed reconnect.
        return


class _Live(Response):
    """Own the upstream connection until ASGI completes or the browser disconnects."""

    def __init__(self, sessions: dict[str, Session], key: str):
        super().__init__()
        self.sessions, self.key = sessions, key

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        session = self.sessions.get(self.key)
        if session is None or session.started or session.expires <= time.monotonic():
            await Response(status_code=410)(scope, receive, send)
            return
        session.started = True
        started = False
        try:
            async with aclosing(session.chunks()) as chunks:
                first = await anext(chunks, None)
                if not first or session.stopped.is_set():
                    await Response(status_code=410 if session.stopped.is_set() else 502)(
                        scope, receive, send
                    )
                    return
                stream = StreamingResponse(
                    _prepend(first, chunks),
                    media_type="audio/mpeg",
                    headers={
                        "Cache-Control": "no-store",
                        "X-Content-Type-Options": "nosniff",
                        "Cross-Origin-Resource-Policy": "same-origin",
                        "Content-Security-Policy": "sandbox",
                        "X-Accel-Buffering": "no",
                        "Accept-Ranges": "none",
                    },
                )
                started = True
                await stream(scope, receive, send)
        except InvalidTaf:
            if not started:
                await Response(status_code=502)(scope, receive, send)
        finally:
            session.close()
            self.sessions.pop(self.key, None)


class LiveRadio:
    def __init__(self) -> None:
        self.sessions: dict[str, Session] = {}

    def shutdown(self) -> None:
        for session in self.sessions.values():
            session.close()
        self.sessions.clear()

    def _expire(self, key: str) -> None:
        session = self.sessions.pop(key, None)
        if session:
            session.close()

    def install(self, app: FastAPI, service: Service) -> None:
        @app.post("/api/radio/live", status_code=201)
        async def open_station(spec: LiveRequest) -> Ticket:
            """Issue a one-use URL for a direct MP3 stream. Opening the URL starts playback."""
            try:
                url = station(spec.url)
            except InvalidTaf as exc:
                raise HTTPException(422, str(exc)) from exc
            now = time.monotonic()
            if len(self.sessions) >= 3:
                raise HTTPException(429, "Stop a radio session before starting another")
            key = secrets.token_urlsafe(24)
            session = Session(url, now + 3600, options=current(service))
            self.sessions[key] = session
            session.timer = asyncio.get_running_loop().call_later(3600, self._expire, key)
            return Ticket(id=key, stream_url=f"/api/radio/live/{key}", expires_in=3600)

        @app.get(
            "/api/radio/live/{key}",
            response_class=Response,
            responses={200: {"content": {"audio/mpeg": {}}}},
        )
        async def live_audio(key: str, request: Request) -> Response:
            if request.headers.get("sec-fetch-site") == "cross-site":
                raise HTTPException(403)
            return _Live(self.sessions, key)

        @app.delete("/api/radio/live/{key}", status_code=204)
        async def stop_station(key: str) -> Response:
            self._expire(key)
            return Response(status_code=204)
