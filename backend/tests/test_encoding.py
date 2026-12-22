"""Encode generated tones, verify TAF timing, then decode with the bundled FFmpeg."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from grizzlycloud import media_radio
from grizzlycloud.api import create_app
from grizzlycloud.service import Service
from grizzlycloud.taf import timing
from httpx import ASGITransport, AsyncClient
from test_media_jobs import _ffmpeg, _finish, _tone, _upload


@pytest.fixture
async def service(tmp_path: Path) -> AsyncIterator[Service]:
    library = Service(tmp_path)
    await library.start()
    try:
        yield library
    finally:
        await library.close()


@pytest.fixture
async def api(service: Service) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(
        transport=ASGITransport(app=create_app(service)), base_url="http://localhost"
    ) as client:
        yield client


@pytest.mark.parametrize(
    ("bitrate", "first", "later"),
    [
        (64000, 22, 25),
        (96000, 14, 16),
        (124400, 11, 13),
        (128000, 11, 12),
    ],
)
async def test_profile(
    api: AsyncClient, service: Service, bitrate: int, first: int, later: int
) -> None:
    tone = _tone(550)
    original = await _upload(api, "Default.wav", tone)
    assert (await api.put("/api/encoding", json={"bitrate": bitrate})).status_code == 200
    source = await _upload(api, "Source.wav", tone)
    assert (original == source) == (bitrate == 124400)
    direct = await api.post("/api/media", files={"file": ("Same.wav", tone)})
    assert direct.json()["id"] == source
    document = await api.post(
        "/api/jobs/playlist", json={"title": "Together", "media_ids": [source] * 3}
    )
    job = await _finish(api, document.json())
    assert job["status"] == "completed", job
    item = await service.media(job["media_id"])
    assert item
    info = timing(item.path)
    start = first * 960 - 312
    block = later * 960
    second = start + ((48000 - start + block - 1) // block) * block
    third = second + ((48000 + block - 1) // block) * block
    assert info.starts == (0, second, third)
    assert info.duration == third + 48000
    encoded = (await api.get(f"/api/media/{item.id}/audio")).content
    assert encoded[512:516] == b"OggS" and encoded[4096:4100] == b"OggS"
    assert encoded[512 + 27] == min(bitrate // 400, 255)
    pcm = _ffmpeg(encoded, "-ac", "1", "-ar", "48000", "-f", "s16le")
    assert len(pcm) == info.duration * 2


async def test_encoding_settings(api: AsyncClient, service: Service) -> None:
    url = "/api/encoding"
    defaults = (await api.get(url)).json()
    assert defaults == {
        "bitrate": 124400,
        "stream_buffer_ms": 4000,
        "stream_restart": False,
        "sweep_startup_buffer": False,
        "sweep_delay_ms": 2000,
        "stream_max_mib": 192,
        "capture_max_mib": 12,
    }
    settings = {
        "bitrate": 96000,
        "stream_buffer_ms": 750,
        "stream_restart": True,
        "sweep_startup_buffer": True,
        "sweep_delay_ms": 180,
        "stream_max_mib": 42,
        "capture_max_mib": 3,
    }
    assert (await api.put(url, json=settings)).json() == settings
    await service.close()
    await service.start()
    assert (await api.get(url)).json() == settings
    for changes in [
        {"bitrate": 127999},
        {"stream_buffer_ms": 4001},
        {"stream_restart": 1},
        {"sweep_delay_ms": 10001},
        {"stream_max_mib": 193},
        {"capture_max_mib": 0},
        {"capture_max_mib": True},
        {"extra": "arbitrary"},
    ]:
        assert (await api.put(url, json=changes)).status_code == 422
    assert (await api.get(url)).json() == settings
    assert (await api.put(url, json={})).json() == defaults


async def test_tighter_radio_limits(
    api: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Synthetic 128 kbit/s MPEG frames. No DNS, sockets, real playback or external clock delays.
    frame = bytes.fromhex("fffb9400") + bytes(380)
    assert media_radio._frame_length(frame, 0) == len(frame)
    stream = frame * 4000

    class Reader:
        remaining = stream

        async def read(self, size: int) -> bytes:
            data, self.remaining = self.remaining[:size], self.remaining[size:]
            return data

    @asynccontextmanager
    async def simulated(*args: object) -> AsyncIterator[tuple[Any, bytes]]:
        yield SimpleNamespace(content=Reader(), content_length=None, close=lambda: None), frame

    monkeypatch.setattr(media_radio, "_audio", simulated)
    settings = {"stream_max_mib": 1, "capture_max_mib": 1, "stream_buffer_ms": 100}
    assert (await api.put("/api/encoding", json=settings)).status_code == 200
    station = "https://example.invalid/audio"
    ticket = (await api.post("/api/radio/live", json={"url": station})).json()
    # Do not let the test wait for playback pacing. Advance the radio clock only.
    import itertools
    import time

    monkeypatch.setattr(
        media_radio, "time", SimpleNamespace(monotonic=itertools.count(time.monotonic()).__next__)
    )
    playback = await api.get(ticket["stream_url"])
    assert playback.status_code == 200
    assert 1024**2 - 17000 < len(playback.content) <= 1024**2
    assert len(playback.content) % len(frame) == 0
    target = tmp_path / "capture.mp3"
    await media_radio.capture(
        media_radio.station(station),
        180,
        target,
        lambda _: None,
        media_radio.Encoding(capture_max_mib=1),
    )
    assert 1024**2 - len(frame) < target.stat().st_size <= 1024**2
