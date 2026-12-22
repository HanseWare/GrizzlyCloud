"""Synthetic event timelines and a real isolated end-to-end WAV import."""

import io
import sqlite3
import wave
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from grizzlycloud.device import create_device_app, record_rtnl
from grizzlycloud.service import Service, TagChange
from starlette.types import Receive, Scope, Send

from lab.playback import cursor, inspect_attempts, main, write_tone

RUID = "563412abefbeadde"
BOX = "private-speaker"
MEDIA = "d" * 64
TAG = bytes.fromhex("12 1c 09 0100000000000000 10 01 18 00 20 0f 28 b343 32 08 ab123456deadbeef")
PLAY = bytes.fromhex("1a 07 0d 01000000 10 0c")


def _prepare(path: Path) -> None:
    db = sqlite3.connect(path / "library.sqlite3")
    with db:
        db.execute("CREATE TABLE media (id TEXT PRIMARY KEY, size INTEGER, audio_id INTEGER)")
        db.execute(
            "CREATE TABLE events (id INTEGER PRIMARY KEY,at TEXT,kind TEXT,box TEXT,ruid TEXT,media_id TEXT,detail TEXT)"
        )
        db.execute("INSERT INTO media VALUES(?,?,?)", (MEDIA, 8192, 11))
        db.execute("INSERT INTO media VALUES(?,?,?)", ("e" * 64, 8192, 11))
    db.close()


def _add(
    path: Path,
    kind: str,
    *,
    box: str = BOX,
    ruid: str = RUID,
    media: str = MEDIA,
    detail: str = "",
    delay: int = 0,
) -> None:
    db = sqlite3.connect(path / "library.sqlite3")
    with db:
        at = (datetime.now(UTC) + timedelta(seconds=delay)).isoformat()
        db.execute(
            "INSERT INTO events VALUES(NULL,?,?,?,?,?,?)", (at, kind, box, ruid, media, detail)
        )
    db.close()


def _inspect(path: Path, after: int = 0) -> int:
    return main(["check", "--data", str(path), "--after", str(after), "--ruid", RUID.upper()])


def test_tone_is_new_and_never_overwrites(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "private.wav"
    assert main(["tone", "--out", str(target)]) == 0
    original = target.read_bytes()
    with wave.open(io.BytesIO(original), "rb") as wav:
        assert wav.getnchannels() == 1 and wav.getsampwidth() == 2
        assert wav.getframerate() == 48000 and wav.getnframes() == 240000
        assert any(wav.readframes(500))
    assert main(["tone", "--out", str(target), "--variant", "2"]) == 2
    assert target.read_bytes() == original
    assert list(tmp_path.iterdir()) == [target]
    report = capsys.readouterr()
    assert "private" not in report.out + report.err


def test_separate_boxes_cursor_and_privacy(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _prepare(tmp_path)
    _add(tmp_path, "tag.valid")
    assert main(["cursor", "--data", str(tmp_path)]) == 0
    assert capsys.readouterr().out.strip() == "1"
    _add(tmp_path, "content.requested")
    _add(tmp_path, "content.response", detail="HTTP 200 · 8192 B")
    _add(tmp_path, "playback.started", box="other")
    assert _inspect(tmp_path, after=1) == 1
    assert _inspect(tmp_path) == 1
    _add(tmp_path, "playback.started")
    _add(tmp_path, "playback.audio_id", detail="11")

    def snapshot() -> dict[str, tuple[int, bytes]]:
        return {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in tmp_path.iterdir()}

    before = snapshot()
    assert _inspect(tmp_path) == 0
    assert snapshot() == before
    report = capsys.readouterr().out
    assert "matching audio ID" in report
    assert "without playback start" in report
    assert all(value not in report for value in (RUID, BOX, MEDIA, str(tmp_path)))
    _add(tmp_path, "playback.audio_id", detail="12")
    assert _inspect(tmp_path) == 1


@pytest.mark.parametrize(
    "reason",
    [
        "tag.removed",
        "box.seen",
        "tag.valid",
        "tag.invalid",
        "tag.updated",
        "playback.stopped",
        "foreign media",
        "range",
        "short",
        "timeout",
        "wrong tag",
        "swapped",
    ],
)
def test_no_combining_unrelated_evidence(tmp_path: Path, reason: str) -> None:
    _prepare(tmp_path)
    _add(tmp_path, "tag.valid")
    if reason == "swapped":
        _add(tmp_path, "playback.started")
    _add(tmp_path, "content.requested")
    detail = {"range": "HTTP 206 · 8192 B", "short": "HTTP 200 · 8191 B"}.get(
        reason, "HTTP 200 · 8192 B"
    )
    _add(
        tmp_path,
        "content.response",
        detail=detail,
        media="e" * 64 if reason == "foreign media" else MEDIA,
    )
    if "." in reason:
        _add(tmp_path, reason)
    if reason != "swapped":
        _add(
            tmp_path,
            "playback.started",
            delay=180 if reason == "timeout" else 0,
            ruid="0" * 16 if reason == "wrong tag" else RUID,
        )
    assert _inspect(tmp_path) == 1


@pytest.mark.parametrize("early_response", [True, False])
def test_request_just_before_tag(tmp_path: Path, early_response: bool) -> None:
    _prepare(tmp_path)
    _add(tmp_path, "content.requested")
    if early_response:
        _add(tmp_path, "content.response", detail="HTTP 200 · 8192 B")
    _add(tmp_path, "tag.valid", box="other", ruid="0" * 16)
    _add(tmp_path, "tag.valid")
    _add(tmp_path, "playback.audio_id", detail="11")
    _add(tmp_path, "playback.started")
    if not early_response:
        _add(tmp_path, "content.response", detail="HTTP 200 · 8192 B")
    assert inspect_attempts(tmp_path, 0, RUID) == {
        "Full local response + playback start + matching audio ID": 1
    }
    assert _inspect(tmp_path, after=1) == 1
    _add(tmp_path, "tag.valid")
    _add(tmp_path, "playback.started")
    assert inspect_attempts(tmp_path, 0, RUID) == {
        "Full local response + playback start + matching audio ID": 1,
        "Possible SD playback without a prior local request": 1,
    }


@pytest.mark.parametrize(
    "reason",
    [
        "tag.removed",
        "tag.invalid",
        "tag.updated",
        "box.seen",
        "playback.stopped",
        "playback.started",
        "another placement",
        "wrong box",
        "wrong tag",
        "wrong media",
        "missing media",
        "wrong audio",
        "no audio",
        "expired",
        "range",
        "partial",
    ],
)
def test_early_request_cannot_cross_boundaries(tmp_path: Path, reason: str) -> None:
    _prepare(tmp_path)
    box = "other" if reason == "wrong box" else BOX
    tag = "0" * 16 if reason == "wrong tag" else RUID
    media = "e" * 64 if reason == "wrong media" else MEDIA
    delay = -3 if reason == "expired" else 0
    _add(tmp_path, "content.requested", box=box, ruid=tag, media=media, delay=delay)
    detail = {"range": "HTTP 206 · 8192 B", "partial": "HTTP 200 · 8191 B"}.get(
        reason, "HTTP 200 · 8192 B"
    )
    _add(tmp_path, "content.response", box=box, ruid=tag, media=media, detail=detail)
    if "." in reason:
        _add(tmp_path, reason)
    if reason == "another placement":
        _add(tmp_path, "tag.valid", ruid="0" * 16)
    _add(tmp_path, "tag.valid", media="" if reason == "missing media" else MEDIA)
    _add(tmp_path, "playback.started")
    if reason != "no audio":
        _add(tmp_path, "playback.audio_id", detail="12" if reason == "wrong audio" else "11")
    assert _inspect(tmp_path) == 1


def test_possible_sd_and_expired_cursor(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _inspect(tmp_path) == 2 and not list(tmp_path.iterdir())
    _prepare(tmp_path)
    _add(tmp_path, "tag.valid")
    _add(tmp_path, "playback.started")
    assert _inspect(tmp_path) == 1 and "Possible SD playback" in capsys.readouterr().out
    db = sqlite3.connect(tmp_path / "library.sqlite3")
    with db:
        db.execute("DELETE FROM events WHERE id=1")
    db.close()
    assert _inspect(tmp_path) == 2
    assert _inspect(tmp_path, 99) == 2


async def test_real_library_and_local_protocol(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GRIZZLYCLOUD_UPSTREAM_CONFIG", raising=False)
    monkeypatch.setenv("GRIZZLYCLOUD_TEST_RUID", RUID)
    signal = tmp_path / "test.wav"
    write_tone(signal, 3)
    service = Service(tmp_path / "library")
    await service.start()
    try:
        with signal.open("rb") as source:
            media = await service.add_media(source, "Synthetic", ".wav")
        await service.assign(RUID, TagChange(media_id=media.id))
        before = cursor(service.data_dir)
        await record_rtnl(service, BOX, TAG)
        app = create_device_app(service)

        async def caller(scope: Scope, receive: Receive, send: Send) -> None:
            scope["state"] = {"box_id": BOX}
            await app(scope, receive, send)

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=caller), base_url="https://test"
        ) as box:
            response = await box.get(
                "/v2/content/" + RUID, headers={"Authorization": "BD " + "0" * 64}
            )
            assert response.content == media.path.read_bytes()
        await record_rtnl(service, BOX, PLAY)
        assert main(["check", "--data", str(service.data_dir), "--after", str(before)]) == 0
        assert sum(inspect_attempts(service.data_dir, before, RUID).values()) == 1
    finally:
        await service.close()
