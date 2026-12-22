"""Exercise bounded radio reads without sockets or external audio."""

import asyncio
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import aiohttp
import pytest
from grizzlycloud import media_radio
from grizzlycloud.encoding_settings import Encoding
from grizzlycloud.taf import InvalidTaf

FRAME = bytes.fromhex("fffb9400") + bytes(380)
STATION = media_radio.station("https://example.invalid/audio")


class Stream:
    def __init__(self, chunks: list[bytes | Exception]) -> None:
        self.chunks = chunks

    async def read(self, size: int) -> bytes:
        if not self.chunks:
            return b""
        data = self.chunks.pop(0)
        if isinstance(data, Exception):
            raise data
        if len(data) > size:
            self.chunks.insert(0, data[size:])
        return data[:size]

    async def readexactly(self, size: int) -> bytes:
        data = await self.read(size)
        if len(data) < size:
            raise asyncio.IncompleteReadError(data, size)
        return data


def connection(chunks: list[bytes | Exception], finite: bool = False) -> Any:
    return SimpleNamespace(
        content=Stream(chunks), close=lambda: None, content_length=800 if finite else None
    )


async def test_duration_prebuffer_and_sweep() -> None:
    options = Encoding(stream_buffer_ms=70)
    response = connection([FRAME, FRAME, FRAME, FRAME])
    data = await media_radio._startup(response, FRAME, options, True)
    assert data == FRAME * 3 and len(response.content.chunks) == 2

    # A fast server cannot make the reader discard an unlimited amount of data.
    options = Encoding(sweep_startup_buffer=True, sweep_delay_ms=500)
    response = connection([bytes(256 * 1024 - len(FRAME)), FRAME * 4])
    result = await media_radio._startup(response, FRAME, options, False)
    assert result == FRAME * 4
    with pytest.raises(InvalidTaf):
        await media_radio._startup(connection([]), FRAME, options, False)
    zero = Encoding(sweep_startup_buffer=True, sweep_delay_ms=0)
    assert await media_radio._startup(connection([]), FRAME, zero, False) == FRAME


async def test_sweep_stops_at_deadline() -> None:
    class Paused(Stream):
        async def read(self, size: int) -> bytes:
            if len(self.chunks) == 2:
                self.chunks.pop(0)
                await asyncio.sleep(10)
            return await super().read(size)

    reply = connection([])
    reply.content = Paused([b"", FRAME * 3])
    options = Encoding(sweep_startup_buffer=True, sweep_delay_ms=10)
    async with asyncio.timeout(1):
        assert await media_radio._startup(reply, FRAME, options, False) == FRAME * 3


@pytest.mark.parametrize("record", [False, True])
async def test_bounded_reconnects_drop_partial_frames(
    record: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    attempts = 0

    @asynccontextmanager
    async def simulated(*args: object) -> AsyncIterator[tuple[Any, bytes]]:
        nonlocal attempts
        attempts += 1
        tail: list[bytes | Exception] = [aiohttp.ServerDisconnectedError()] if attempts == 1 else []
        yield connection(tail), FRAME * 2 + FRAME[:16]

    monkeypatch.setattr(media_radio, "_audio", simulated)
    options = Encoding(stream_buffer_ms=0, stream_restart=True)
    if record:
        target = tmp_path / "test.mp3"
        await media_radio.capture(STATION, 6, target, lambda n: None, options)
        data = target.read_bytes()
    else:
        session = media_radio.Session(STATION, time.monotonic() + 10, options)
        data = b"".join([part async for part in session.chunks()])
    assert data == FRAME * 6 and attempts == 3


@pytest.mark.parametrize("finite, restart", [(True, True), (False, False)])
async def test_no_replay_of_finite_or_disabled_streams(
    finite: bool, restart: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    @asynccontextmanager
    async def simulated(*args: object) -> AsyncIterator[tuple[Any, bytes]]:
        yield connection([], finite), FRAME * 2

    monkeypatch.setattr(media_radio, "_audio", simulated)
    session = media_radio.Session(STATION, time.monotonic() + 30, Encoding(stream_restart=restart))
    assert [part async for part in session.chunks()] == [FRAME * 2]


async def test_interruption_during_prebuffer_preserves_complete_frames(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts = 0

    @asynccontextmanager
    async def simulated(*args: object) -> AsyncIterator[tuple[Any, bytes]]:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            yield connection([aiohttp.ServerDisconnectedError()]), FRAME * 2 + FRAME[:8]
        else:
            yield connection([], finite=True), FRAME * 2

    monkeypatch.setattr(media_radio, "_audio", simulated)
    session = media_radio.Session(STATION, time.monotonic() + 10, Encoding(stream_restart=True))
    assert [part async for part in session.chunks()] == [FRAME * 2, FRAME * 2]
    assert attempts == 2


async def test_rejected_response_never_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts = 0

    @asynccontextmanager
    async def simulated(*args: object) -> AsyncIterator[tuple[Any, bytes]]:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise InvalidTaf("Station was denied")
        yield connection([]), FRAME * 2

    monkeypatch.setattr(media_radio, "_audio", simulated)
    session = media_radio.Session(STATION, time.monotonic() + 10, Encoding(stream_restart=True))
    with pytest.raises(InvalidTaf):
        await anext(session.chunks())
    assert attempts == 1


async def test_cancellation_prevents_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts = 0

    @asynccontextmanager
    async def simulated(*args: object) -> AsyncIterator[tuple[Any, bytes]]:
        nonlocal attempts
        attempts += 1
        yield connection([]), FRAME * 2

    monkeypatch.setattr(media_radio, "_audio", simulated)
    session = media_radio.Session(STATION, time.monotonic() + 10, Encoding(stream_restart=True))
    chunks = session.chunks()
    assert await anext(chunks) == FRAME * 2
    waiting = asyncio.create_task(anext(chunks, None))
    await asyncio.sleep(0.01)
    session.close()
    assert await waiting is None
    assert attempts == 1
