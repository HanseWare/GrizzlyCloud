"""Opaque, operator-pinned V1 images. No firmware parsing, execution or device discovery."""

import argparse
import hashlib
import os
import re
import stat
import tempfile
import time
from pathlib import Path
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, model_validator

LIMIT = 16 * 1024**2


class Image(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, hide_input_in_errors=True)
    source: Literal["local", "cache"]
    slot: int = Field(ge=2, le=6)
    current: int = Field(ge=0, lt=2**32)
    version: int = Field(ge=1, lt=2**32)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def check_version(self) -> "Image":
        if self.version <= self.current:
            raise ValueError("Expected an increasing operator-declared version")
        return self

    def filename(self, identity: str, origin: str) -> str:
        if self.source == "local":
            return f"{self.sha256}.bin"
        seed = f"{identity} {origin} {self.slot} {self.current} {self.version} {self.sha256}"
        return hashlib.sha256(seed.encode("ascii")).hexdigest() + ".cache"


def _folder(root: Path) -> Path:
    folder = root / "firmware-v1"
    if root.is_symlink() or root.is_junction() or folder.is_symlink() or folder.is_junction():
        raise OSError("Untrusted firmware directory")
    return folder


def _check(data: bytes, expected: str) -> None:
    if not 0 < len(data) <= LIMIT or hashlib.sha256(data).hexdigest() != expected:
        raise OSError("Missing or unexpected firmware data")


def _read(path: Path, expected: str, ttl: int | None = None) -> bytes:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= LIMIT:
        raise OSError("Expected a bounded regular file")
    if ttl is not None and not 0 <= time.time() - info.st_mtime < ttl:
        raise OSError("Expired firmware cache entry")
    with path.open("rb") as file:
        data = file.read(LIMIT + 1)
    _check(data, expected)
    return data


def _target(root: Path, name: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{64}\.(?:bin|cache)", name):
        raise OSError("Invalid firmware storage key")
    target = _folder(root) / name
    if target.is_symlink() or target.is_junction():
        raise OSError("Untrusted firmware target")
    return target


def load(root: Path, name: str, expected: str, ttl: int | None) -> bytes | None:
    target = _target(root, name)
    try:
        return _read(target, expected, ttl)
    except OSError:
        if ttl is None:
            raise
        return None


def store(root: Path, name: str, data: bytes, expected: str) -> None:
    """Commit a complete verified file atomically, never a partial download."""
    _check(data, expected)
    target = _target(root, name)
    target.parent.mkdir(mode=0o700, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as file:
            temporary = Path(file.name)
            file.write(data)
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


async def receive(reply: httpx.Response, expected: str) -> bytes:
    """Buffer the bounded response before publication or delivery."""
    length = reply.headers.get("content-length", "")
    mime = reply.headers.get("content-type", "").split(";")[0].strip().lower()
    if (
        reply.status_code != 200
        or mime not in {"application/octet-stream", "binary/octet-stream"}
        or reply.headers.get("content-encoding", "identity") != "identity"
        or "content-range" in reply.headers
        or "transfer-encoding" in reply.headers
        or not re.fullmatch("[0-9]{1,8}", length)
        or not 0 < int(length) <= LIMIT
    ):
        raise OSError("Unsupported OTA response")
    size = int(length)
    data = bytearray()
    async for chunk in reply.aiter_raw(65536):
        if len(data) + len(chunk) > size:
            raise OSError("Unexpected OTA length")
        data.extend(chunk)
    if len(data) != size:
        raise OSError("Incomplete OTA response")
    result = bytes(data)
    _check(result, expected)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Stage a verified private image without enabling delivery"
    )
    parser.add_argument(
        "--data", type=Path, required=True, help="Existing GrizzlyCloud data directory"
    )
    parser.add_argument(
        "--sha256", required=True, help="Expected lowercase SHA-256 from a trusted source"
    )
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    if not re.fullmatch("[a-f0-9]{64}", args.sha256):
        parser.error("Expected a lowercase SHA-256 digest")
    try:
        store(args.data, args.sha256 + ".bin", _read(args.file, args.sha256), args.sha256)
    except OSError:
        parser.error("Cannot stage file. Check size, permissions and expected digest.")


if __name__ == "__main__":
    main()
