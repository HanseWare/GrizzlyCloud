"""Bounded text output for recognized decoded events. No frames, IDs or free text."""

import asyncio
import logging
import os
import re
import sys
import tempfile
import threading
from collections import deque
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

LIMIT = 256 * 1024
EVENTS = {
    "tag.valid",
    "tag.invalid",
    "tag.removed",
    "playback.started",
    "playback.starting",
    "playback.stopped",
    "playback.audio_id",
    "volume.changed",
    "ear.up",
    "ear.down",
    "knock.forward",
    "knock.backward",
    "tilt.forward",
    "tilt.backward",
    "charger.on",
    "charger.off",
}
_LINE = re.compile(
    rb"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{6})?\+00:00  ([a-z_.]+)(  -?\d{1,10})?\n"
)
_LOG = logging.getLogger("grizzlycloud")


class LogSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool = True
    file: bool = False
    level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "WARNING"
    color: bool = True

    @model_validator(mode="after")
    def enabled_for_file(self) -> "LogSettings":
        if self.file and not self.enabled:
            raise ValueError("File logging requires decoded logging")
        return self


class LogStatus(BaseModel):
    settings: LogSettings
    size: int
    limit: int
    failed: bool
    dropped: int
    preview: list[str]


class _Formatter(logging.Formatter):
    def __init__(self, color: bool):
        super().__init__("%(levelname)s %(name)s %(message)s")
        self.color = color

    def format(self, record: logging.LogRecord) -> str:
        text = super().format(record)
        if self.color and sys.stderr.isatty():
            code = 31 if record.levelno >= 40 else 33 if record.levelno >= 30 else 36
            return f"\033[{code}m{text}\033[0m"
        return text


def _console(settings: LogSettings) -> None:
    _LOG.setLevel(settings.level)
    handler = next((h for h in _LOG.handlers if h.name == "grizzlycloud-console"), None)
    if isinstance(handler, logging.StreamHandler) and handler.stream is not sys.stderr:
        _LOG.removeHandler(handler)
        handler = None
    if handler is None:
        handler = logging.StreamHandler()
        handler.name = "grizzlycloud-console"
        _LOG.addHandler(handler)
    handler.setFormatter(_Formatter(settings.color))
    _LOG.propagate = False


class HumanLog:
    def __init__(self, folder: Path):
        self.config = folder / "logging.json"
        self.path = folder / "rtnl.log"
        self.previous = folder / "rtnl.log.1"
        self.settings = LogSettings()
        self.pending: deque[bytes] = deque(maxlen=256)
        self.worker: asyncio.Task[None] | None = None
        self.lock = threading.Lock()
        self.edit = asyncio.Lock()
        self.failed = False
        self.dropped = 0
        try:
            if self.config.is_file():
                self.settings = LogSettings.model_validate_json(self.config.read_bytes())
        except (OSError, ValueError):
            self.failed = True
            self.settings = LogSettings(enabled=False)
        _console(self.settings)

    def _save(self, settings: LogSettings) -> None:
        with tempfile.NamedTemporaryFile(dir=self.config.parent, delete=False) as handle:
            temporary = Path(handle.name)
            try:
                handle.write(settings.model_dump_json().encode())
                handle.flush()
                os.fsync(handle.fileno())
                handle.close()
                temporary.replace(self.config)
            finally:
                handle.close()
                temporary.unlink(missing_ok=True)

    async def update(self, settings: LogSettings) -> None:
        async with self.edit:
            await asyncio.to_thread(self._save, settings)
            self.settings = settings
            _console(settings)
            self.failed = False
            if not settings.file:
                await self.drain()

    def record(self, at: str, kind: str, detail: str | None) -> None:
        if not self.settings.enabled or kind not in EVENTS:
            return
        value = ""
        if kind == "volume.changed" and detail and re.fullmatch(r"-?[0-9]{1,10}", detail):
            value = "  " + detail
        if _LOG.isEnabledFor(logging.INFO):
            _LOG.info("RTNL %s%s", kind, value)
        if not self.settings.file:
            return
        if len(self.pending) == self.pending.maxlen:
            self.dropped += 1
        self.pending.append(f"{at}  {kind}{value}\n".encode())
        if self.worker is None or self.worker.done():
            self.worker = asyncio.create_task(self._flush())

    async def _flush(self) -> None:
        while self.pending:
            batch = list(self.pending)
            self.pending.clear()
            try:
                await asyncio.to_thread(self._append, batch)
            except OSError:
                self.failed = True
                self.dropped += len(batch)

    async def drain(self) -> None:
        if self.worker:
            await asyncio.shield(self.worker)

    @staticmethod
    def _size(path: Path) -> int:
        if path.is_symlink() or path.is_junction():
            raise OSError("Linked log path")
        try:
            stat = path.stat()
        except FileNotFoundError:
            return 0
        if not path.is_file() or stat.st_nlink != 1 or stat.st_size > LIMIT:
            raise OSError("Unexpected log file")
        return stat.st_size

    def _append(self, batch: list[bytes]) -> None:
        with self.lock:
            size = self._size(self.path)
            self._size(self.previous)
            chunk = bytearray()
            for line in batch:
                if size + len(chunk) + len(line) > LIMIT:
                    if chunk:
                        self._write(chunk)
                    self.path.replace(self.previous)
                    chunk.clear()
                    size = 0
                chunk.extend(line)
            if chunk:
                self._write(chunk)

    def _write(self, chunk: bytearray) -> None:
        flags = os.O_APPEND | os.O_CREAT | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0)
        with os.fdopen(os.open(self.path, flags, 0o600), "ab") as handle:
            handle.write(chunk)

    def _read(self) -> bytes:
        with self.lock:
            result = bytearray()
            for path in (self.previous, self.path):
                if self._size(path):
                    with path.open("rb") as handle:
                        for line in handle.read(LIMIT).splitlines(keepends=True):
                            match = _LINE.fullmatch(line)
                            if (
                                match
                                and match[1].decode() in EVENTS
                                and (not match[2] or match[1] == b"volume.changed")
                            ):
                                result.extend(line)
            return bytes(result)

    async def download(self) -> bytes:
        await self.drain()
        return await asyncio.to_thread(self._read)

    async def status(self) -> LogStatus:
        try:
            data = await self.download()
        except OSError:
            self.failed = True
            data = b""
        return LogStatus(
            settings=self.settings,
            size=len(data),
            limit=LIMIT * 2,
            failed=self.failed,
            dropped=self.dropped,
            preview=data.decode().splitlines()[-8:],
        )
