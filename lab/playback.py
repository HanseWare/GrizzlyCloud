"""Generate an original test melody or inspect GrizzlyCloud playback evidence offline."""

import argparse
import math
import os
import re
import sqlite3
import sys
import time
import wave
from array import array
from collections import Counter
from collections.abc import Iterator, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import NoReturn

from grizzlycloud.uid import UID

_RATE = 48_000
_SESSION_SECONDS = 120
_EARLY_REQUEST_SECONDS = 1
_RESPONSE = re.compile(r"HTTP 200 · ([0-9]{1,12}) B")
_CONFIRMED = "Full local response + playback start + matching audio ID"
_TRANSFER = "Full local response + playback start (audio ID unavailable)"
_SUCCESS = {_CONFIRMED, _TRANSFER}


def write_tone(path: Path, variant: int) -> None:
    """Create five seconds of quiet, percussive mono PCM for a tag test."""
    if path.suffix.lower() != ".wav":
        raise ValueError("Choose a WAV destination")
    # Two short ascending gestures, a pause and a variant-specific answer.
    phrase = [0, 7, 11, 14, None, 12, 4, 9, None, 5, 12, 7, 16, None, 11, 7 + variant]
    signal = array("h")
    beat = _RATE * 5 // len(phrase)
    for offset in phrase:
        if offset is None:
            signal.extend([0] * beat)
            continue
        frequency = 261.625565 * 2 ** (offset / 12)
        for i in range(beat):
            t = i / _RATE
            envelope = min(1.0, i / 240, (beat - i - 1) / 1400) * math.exp(-6 * t)
            angle = math.tau * frequency * t
            sample = math.sin(angle) + 0.18 * math.sin(2 * angle) + 0.07 * math.sin(3 * angle)
            signal.append(round(5200 * envelope * sample))
    if sys.byteorder != "little":
        signal.byteswap()
    with path.open("xb") as target, wave.open(target, "wb") as output:
        output.setparams((1, 2, _RATE, 0, "NONE", "NONE"))
        output.writeframes(signal.tobytes())


@contextmanager
def _snapshot(data: Path) -> Iterator[sqlite3.Connection]:
    path = (data / "library.sqlite3").absolute()
    # Read a short transaction with SQLite's ordinary reader lock, never an
    # immutable view of a moving file. Avoid opening a WAL which may need SHM.
    with path.open("rb") as file:
        header = file.read(20)
    if header[:16] != b"SQLite format 3\x00" or header[18:20] != b"\x01\x01":
        raise ValueError("Expected a rollback-journal database")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN")
        yield db


def cursor(data: Path) -> int:
    with _snapshot(data) as db:
        return int(db.execute("SELECT COALESCE(MAX(id),0) FROM events").fetchone()[0])


@dataclass
class _Attempt:
    at: datetime
    media: str | None = None
    any_request: bool = False
    requested: bool = False
    complete: bool = False
    started: bool = False
    audio_id: int | None = None
    reported: int | None = None
    conflict: bool = False
    late_request: bool = False
    early_request: bool = False

    def observe(self, event: sqlite3.Row) -> None:
        kind = event["kind"]
        media = event["media_id"]
        if media:
            if self.media and self.media != media:
                self.conflict = True
            self.media = media
        if kind == "content.requested":
            self.late_request |= self.started and not self.any_request
            self.any_request = True
            self.requested = bool(media)
        elif kind == "content.response" and media and self.requested:
            response = _RESPONSE.fullmatch(event["detail"] or "")
            if (
                response
                and event["size"]
                and event["audio_id"] is not None
                and int(response[1]) == event["size"]
            ):
                self.complete = True
                self.audio_id = event["audio_id"]
        elif kind == "playback.started":
            self.started = True
        elif kind == "playback.audio_id":
            try:
                value = int(event["detail"])
                if self.reported is not None and value != self.reported:
                    self.conflict = True
                self.reported = value
            except (TypeError, ValueError):
                self.conflict = True

    def status(self) -> str:
        if self.conflict or (
            self.reported is not None and self.complete and self.audio_id != self.reported
        ):
            return "Conflicting media or audio ID"
        if self.complete and self.started and not self.late_request:
            if self.early_request and self.reported is None:
                return "Early local response awaiting matching audio ID"
            return _CONFIRMED if self.reported is not None else _TRANSFER
        if self.complete and not self.started:
            return "Full local response without playback start"
        if self.started and (not self.any_request or self.late_request):
            return "Possible SD playback without a prior local request"
        return "Incomplete evidence or partial response"


def inspect_attempts(data: Path, after: int, ruid: str) -> Counter[str]:
    with _snapshot(data) as db:
        first, last = db.execute("SELECT MIN(id), MAX(id) FROM events").fetchone()
        if after < 0 or after > (last or 0) or (first and first > after + 1):
            raise ValueError("Stale cursor")
        rows = db.execute(
            "SELECT e.id,e.at,e.kind,e.box,e.ruid,e.media_id,e.detail,m.size,m.audio_id "
            "FROM events e LEFT JOIN media m ON m.id=e.media_id WHERE e.id>? ORDER BY e.id",
            (after,),
        ).fetchall()

    attempts: list[_Attempt] = []
    active: dict[str, _Attempt] = {}
    # HTTP and RTNL arrive on independent connections. Keep only the most
    # recent unclaimed request per speaker until the next placement.
    pending: dict[str, _Attempt] = {}
    for number, row in enumerate(rows, start=after + 1):
        if row["id"] != number:
            raise ValueError("Event history contains gaps")
        box, kind, tag = row["box"], row["kind"], row["ruid"]
        if kind == "tag.updated" and tag == ruid:
            active.clear()
            pending.clear()
        if not box:
            continue
        at = datetime.fromisoformat(row["at"])
        candidate = pending.get(box)
        if candidate and not 0 <= (at - candidate.at).total_seconds() <= _EARLY_REQUEST_SECONDS:
            pending.pop(box)
            candidate = None
        if kind == "tag.valid":
            active.pop(box, None)
            pending.pop(box, None)
            if tag == ruid:
                if candidate and candidate.media == row["media_id"]:
                    attempt = candidate
                    attempt.at = at
                else:
                    attempt = _Attempt(at, row["media_id"])
                active[box] = attempt
                attempts.append(attempt)
            continue
        current = active.get(box)
        if current is None:
            if kind == "content.requested" and tag == ruid and row["media_id"]:
                candidate = _Attempt(at, row["media_id"], early_request=True)
                candidate.observe(row)
                pending[box] = candidate
            elif candidate and kind == "content.response" and tag == ruid:
                candidate.observe(row)
            elif kind in {
                "box.seen",
                "tag.invalid",
                "tag.removed",
                "content.requested",
                "content.response",
            } or kind.startswith("playback."):
                pending.pop(box, None)
            continue
        elapsed = (at - current.at).total_seconds()
        if (
            not 0 <= elapsed <= _SESSION_SECONDS
            or kind in {"box.seen", "tag.invalid"}
            or (kind in {"tag.removed", "playback.stopped"} and tag in (None, ruid))
        ):
            active.pop(box)
            continue
        if (
            kind in {"content.requested", "content.response"}
            and tag == ruid
            or kind in {"playback.started", "playback.audio_id"}
            and tag in (None, ruid)
        ):
            current.observe(row)
    return Counter(item.status() for item in attempts)


def _check(data: Path, after: int, ruid: str, wait: int) -> int:
    deadline = time.monotonic() + wait
    # Capture slightly delayed audio-ID telemetry before reporting a provisional success.
    settle = None
    while True:
        evidence = inspect_attempts(data, after, ruid)
        now = time.monotonic()
        if _CONFIRMED in evidence or now >= deadline:
            break
        if _TRANSFER in evidence:
            settle = settle or now + 1.5
            if now >= settle:
                break
        else:
            settle = None
        time.sleep(min(0.5, deadline - now))
    if not evidence:
        print("No matching tag.valid event since the cursor.")
    for label, amount in evidence.items():
        print(f"{amount} x {label}")
    print("Server-side evidence only. Confirm audible output at the speaker.")
    return 0 if _SUCCESS.intersection(evidence) else 1


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.exit(2, "Invalid arguments. See --help.\n")


def main(argv: Sequence[str] | None = None) -> int:
    parser = _Parser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    tone = modes.add_parser("tone", help="Create a new five-second WAV file")
    tone.add_argument("--out", type=Path, required=True)
    tone.add_argument("--variant", type=int, choices=range(1, 9), default=1)
    pointer = modes.add_parser("cursor", help="Print the current event cursor as an integer")
    check = modes.add_parser(
        "check", help="Check a test without printing tags, paths or identities"
    )
    for option in (pointer, check):
        option.add_argument("--data", type=Path, required=True)
    check.add_argument("--after", type=int, required=True)
    check.add_argument(
        "--ruid",
        default=os.environ.get("GRIZZLYCLOUD_TEST_RUID"),
        help="Alternatively set GRIZZLYCLOUD_TEST_RUID",
    )
    check.add_argument(
        "--wait", type=int, default=0, help="Seconds to poll for connected evidence, up to 300"
    )
    args = parser.parse_args(argv)
    try:
        if args.mode == "tone":
            write_tone(args.out, args.variant)
            print("Created one five-second WAV. No library or device settings changed.")
        elif args.mode == "cursor":
            print(cursor(args.data))
        else:
            if not args.ruid or not 0 <= args.wait <= 300:
                raise ValueError("Missing or invalid arguments")
            return _check(args.data, args.after, UID.from_ruid(args.ruid).ruid, args.wait)
    except FileExistsError:
        print("The destination already exists. Choose a new WAV file.", file=sys.stderr)
        return 2
    except (OSError, sqlite3.Error, ValueError, TypeError, OverflowError, wave.Error):
        print(
            "Check failed. Verify the input, library availability and cursor retention.",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
