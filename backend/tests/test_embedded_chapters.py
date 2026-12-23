"""Chapters inside MP3 and MP4 files become chapters of the TAF."""

import io
import re
import struct
import subprocess
from pathlib import Path
from typing import Any

import imageio_ffmpeg  # type: ignore[import-untyped]
import pytest
from grizzlycloud.encode import encode_audio, read_chapters
from grizzlycloud.service import Service
from grizzlycloud.taf import BLOCK, timing
from httpx import AsyncClient
from test_encoding import api, service
from test_media_jobs import _ffmpeg, _tone, _upload

__all__ = ["api", "service"]

TITLES = ["Anfang = eins; #1", "Zweites\\Kapitel", ""]
STARTS = [0, 1500, 3200]


def book(folder: Path, name: str, starts: list[int] = STARTS) -> Path:
    def escape(text: str) -> str:
        return re.sub(r"([=;#\\\n])", r"\\\1", text)

    info = ";FFMETADATA1\ntitle=Buch\n"
    for start, end, title in zip(starts, [*starts[1:], 5000], TITLES, strict=False):
        info += f"[CHAPTER]\nTIMEBASE=1/1000\nSTART={start}\nEND={end}\ntitle={escape(title)}\n"
    (folder / "info.txt").write_text(info, encoding="utf-8")
    (folder / "tone.wav").write_bytes(_tone(440, 240000))
    target = folder / name
    subprocess.run(
        [
            *(imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-y", "-i", str(folder / "tone.wav")),
            *("-i", str(folder / "info.txt"), "-map_metadata", "1", "-map_chapters", "1"),
            str(target),
        ],
        check=True,
        timeout=30,
    )
    return target


@pytest.mark.parametrize("name", ["Buch.mp3", "Buch.m4a", "Buch.m4b"])
@pytest.mark.parametrize("bitrate", [64000, 124400])
async def test_chapters_keep_their_position(
    api: AsyncClient, service: Service, tmp_path: Path, name: str, bitrate: int
) -> None:
    source = book(tmp_path, name)
    marks = read_chapters(source)
    assert [mark.title for mark in marks[:2]] == TITLES[:2]
    # FFmpeg subtracts the MP3 encoder delay of about 25 ms.
    assert all(0 <= start - mark.start <= 30 for start, mark in zip(STARTS, marks, strict=True))
    assert (await api.put("/api/encoding", json={"bitrate": bitrate})).status_code == 200
    key = await _upload(api, name, source.read_bytes())
    media = await service.media(key)
    assert media and media.chapters == 3
    details: dict[str, Any] = (await api.get(f"/api/media/{key}/details")).json()
    assert [c["title"] for c in details["chapters"]][:2] == TITLES[:2]
    assert details["chapters"][2]["title"]
    # A chapter starts in the block that contains its position, never late.
    longest = 520 if bitrate == 64000 else 280
    for chapter, expected in zip(details["chapters"], STARTS, strict=True):
        assert 0 <= expected - chapter["start_ms"] <= longest + 30
    assert abs(details["duration_ms"] - 5000) < 100
    data = media.path.read_bytes()
    assert len(_ffmpeg(data[BLOCK:], "-f", "s16le")) == timing(media.path).duration * 4


async def test_unusable_chapters_do_not_block_the_import(
    api: AsyncClient, service: Service, tmp_path: Path
) -> None:
    single = book(tmp_path, "one.mp3", [0])
    assert read_chapters(single) == []
    media = await service.media(await _upload(api, "one.mp3", single.read_bytes()))
    assert media and media.chapters == 1
    # Chapters closer together than one block, and one beyond the end.
    crowded = book(tmp_path, "two.mp3", [0, 10, 4990])
    item = await service.media(await _upload(api, "two.mp3", crowded.read_bytes()))
    assert item and 1 <= item.chapters <= 3
    broken = tmp_path / "broken.mp3"
    broken.write_bytes(b"no audio")
    assert read_chapters(broken) == []


@pytest.mark.parametrize("samples", [480, 2400, 48623])
def test_end_of_audio_and_comment_header(samples: int) -> None:
    """TeddyCloud #619 lost the end. The renamed vendor string had a wrong length."""
    output = io.BytesIO()
    encode_audio(io.BytesIO(_tone(440, samples)), output, ".wav")
    data = output.getvalue()
    assert len(_ffmpeg(data[BLOCK:], "-ac", "1", "-f", "s16le")) == samples * 2
    tags = data[data.index(b"OpusTags") + 8 :]
    (length,) = struct.unpack_from("<I", tags)
    assert tags[4 : 4 + length] == b"GrizzlyCloud"
    assert struct.unpack_from("<I", tags, 4 + length) == (0,)
    assert data[BLOCK + 512 : BLOCK + 516] == b"OggS"
