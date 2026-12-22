"""Optional read-only diagnostics for imported TAFs, independent of speaker playback."""

import hashlib
import zlib
from typing import BinaryIO

from . import taf
from .encode import _REVERSE


class InvalidPage(ValueError):
    def __init__(self, block: int, *, crc: bool = False):
        super().__init__("Invalid Ogg page")
        self.block = block
        self.crc = crc


class InvalidPayload(ValueError):
    pass


def full_payload(source: BinaryIO, size: int, digest: bytes) -> tuple[int, bool]:
    """Check the payload from the current file offset, using bounded block reads."""
    checksum = hashlib.sha1(usedforsecurity=False)  # Legacy TAF payload field
    pages = 0
    serial = None
    samples = 0
    continued = False
    ended = False
    for block, offset in enumerate(range(0, size, taf.BLOCK)):
        length = min(taf.BLOCK, size - offset)
        data = source.read(length)
        if len(data) != length:
            raise InvalidPage(block)
        checksum.update(data)
        pos = 0
        while pos < length:
            header = data[pos : pos + 27]
            if len(header) != 27 or header[:5] != b"OggS\x00" or ended:
                raise InvalidPage(block)
            flags = header[5]
            parts = data[pos + 27 : pos + 27 + header[26]]
            start = pos + 27 + len(parts)
            end = start + sum(parts)
            if not parts or len(parts) != header[26] or end > length:
                raise InvalidPage(block)
            page = data[pos : pos + 22] + bytes(4) + data[pos + 26 : end]
            crc = zlib.crc32(page.translate(_REVERSE), 0xFFFFFFFF) ^ 0xFFFFFFFF
            if crc.to_bytes(4, "big").translate(_REVERSE) != header[22:26]:
                raise InvalidPage(block, crc=True)
            if not pages:
                serial = header[14:18]
            if (
                header[14:18] != serial
                or int.from_bytes(header[18:22], "little") != pages
                or flags & ~7
                or bool(flags & 1) != continued
                or bool(flags & 2) != (pages == 0)
                or (pages == 0 and not data[start:end].startswith(b"OpusHead"))
                or (pages == 1 and not data[start:end].startswith(b"OpusTags"))
            ):
                raise InvalidPage(block)
            granule = int.from_bytes(header[6:14], "little", signed=True)
            if granule != -1:
                if not samples <= granule <= 48000 * 60 * 60 * 48:
                    raise InvalidPage(block)
                samples = granule
            continued = parts[-1] == 255
            ended = bool(flags & 4)
            pages += 1
            pos = end
    if continued or pages < 3 or not samples:
        raise InvalidPage((size - 1) // taf.BLOCK)
    if checksum.digest() != digest or source.read(1):
        raise InvalidPayload("TAF payload checksum mismatch")
    # Some imported files have complete final packets but omit the end-of-stream flag.
    return pages, ended


def bad_chapter(blocks: list[int], timing: taf.Timing) -> int | None:
    """Return the first one-based chapter with a missing, repeated or empty position."""
    previous_block = previous_sample = -1
    for i, (block, sample) in enumerate(zip(blocks or [0], timing.starts, strict=True), 1):
        if (
            (i == 1 and block != 0)
            or block <= previous_block
            or sample <= previous_sample
            or sample >= timing.duration
        ):
            return i
        previous_block = block
        previous_sample = sample
    return None
