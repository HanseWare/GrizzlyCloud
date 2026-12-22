"""Import complete CC3200 audio files. No support for unfinished live streams.

Wire format: https://tonies-wiki.revvox.de/docs/wiki/general/audio-file-format/
"""

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory
from google.protobuf.message import DecodeError

BLOCK = 4096
MAX_SIZE = 512 * 1024**2


def _header_type() -> Any:
    """Describe the five standard wire fields. Ignore vendor-specific extensions."""
    field = descriptor_pb2.FieldDescriptorProto
    schema = descriptor_pb2.FileDescriptorProto(name="audio.proto", syntax="proto2")
    header = schema.message_type.add(name="Audio")
    for number, name, kind in [
        (1, "digest", field.TYPE_BYTES),
        (2, "length", field.TYPE_UINT64),
        (3, "id", field.TYPE_UINT32),
        (4, "chapters", field.TYPE_UINT32),
        (5, "padding", field.TYPE_BYTES),
    ]:
        entry = header.field.add(number=number, name=name, type=kind, label=field.LABEL_REQUIRED)
        if name == "chapters":
            entry.label = field.LABEL_REPEATED
            entry.options.packed = True

    pool = descriptor_pool.DescriptorPool()
    pool.Add(schema)
    return message_factory.GetMessageClass(pool.FindMessageTypeByName("Audio"))


_Header = _header_type()


class InvalidTaf(ValueError):
    pass


def build_header(audio_id: int, size: int, sha1: bytes, chapters: tuple[int, ...] = (0,)) -> bytes:
    """Return one complete 4 KiB header block for an already packetized Opus payload."""
    if len(sha1) != 20:
        raise ValueError("Expected a SHA-1 payload checksum")
    header = _Header(digest=sha1, length=size, id=audio_id, chapters=chapters, padding=b"")
    # Account for the extra byte in the two-byte padding length varint.
    available = BLOCK - 4 - header.ByteSize()
    header.padding = bytes(available - (available > 127))
    if header.ByteSize() != BLOCK - 4:
        raise ValueError("Chapter table does not fit the header")
    return (BLOCK - 4).to_bytes(4, "big") + header.SerializeToString()


@dataclass(frozen=True)
class TafInfo:
    id: str
    audio_id: int
    chapters: int
    size: int


def _pages(data: bytes, index: int) -> int:
    """Walk Ogg lacing values. Several pages may share a block, none can span it."""
    pos = 0
    while pos < len(data):
        if pos + 27 > len(data) or data[pos : pos + 5] != b"OggS\x00":
            raise InvalidTaf("Invalid Ogg page header")
        start = pos + 27 + data[pos + 26]
        end = start + sum(data[pos + 27 : start])
        if end > len(data):
            raise InvalidTaf("Ogg page crosses a 4 KiB boundary")
        if index < 2 and not data[start:end].startswith((b"OpusHead", b"OpusTags")[index]):
            raise InvalidTaf("Expected an Ogg Opus stream")
        index += 1
        pos = end
    return index


def _parse_header(block: bytes) -> Any:
    if len(block) != BLOCK or int.from_bytes(block[:4], "big") != BLOCK - 4:
        raise InvalidTaf("Expected a 4 KiB TAF header")
    header = _Header()
    try:
        header.ParseFromString(block[4:])
    except DecodeError as error:
        raise InvalidTaf("Malformed TAF metadata") from error
    if not header.IsInitialized() or len(header.digest) != 20:
        raise InvalidTaf("Incomplete TAF metadata")
    if not 0 < header.length <= MAX_SIZE - BLOCK:
        raise InvalidTaf("Invalid TAF payload size")
    if any(n * BLOCK >= header.length for n in header.chapters):
        raise InvalidTaf("Chapter beyond end of file")

    return header


@dataclass(frozen=True)
class Timing:
    """Ogg/Opus PCM positions measured in 48 kHz samples."""

    duration: int
    starts: tuple[int, ...]


def timing(path: Path) -> Timing:
    """Seek straight to chapter boundaries, including a partial final page.

    Chapter numbers address 4 KiB Ogg blocks relative to the payload. Ogg stores
    end granules. The start of a chapter is the preceding block's end, corrected
    for the Opus pre-skip at byte 10 of the identification packet (RFC 7845).
    """
    if (
        path.parent.is_symlink()
        or path.parent.is_junction()
        or path.is_symlink()
        or not path.is_file()
    ):
        raise InvalidTaf("Expected a regular TAF file")
    with path.open("rb") as stream:
        header = _parse_header(stream.read(BLOCK))
        first = stream.read(BLOCK)
        if not first:
            raise InvalidTaf("Missing TAF audio")
        _pages(first, 0)
        head = 27 + first[26]
        pre_skip = int.from_bytes(first[head + 10 : head + 12], "little")

        def end(block: int) -> int:
            if not block:
                return 0
            stream.seek(block * BLOCK)
            data = stream.read(BLOCK)
            pos = granule = 0
            while pos < len(data):
                if pos + 27 > len(data) or data[pos : pos + 5] != b"OggS\x00":
                    raise InvalidTaf("Invalid Ogg chapter boundary")
                raw = int.from_bytes(data[pos + 6 : pos + 14], "little", signed=True)
                granule = max(raw, granule)
                start = pos + 27 + data[pos + 26]
                pos = start + sum(data[pos + 27 : start])
            if pos > len(data) or granule > 48_000 * 60 * 60 * 48:
                raise InvalidTaf("Invalid Ogg timestamps")
            return max(0, granule - pre_skip)

        last = (header.length + BLOCK - 1) // BLOCK
        duration = end(last)
        if last > 1:
            duration = max(duration, end(last - 1))
        starts = tuple(end(block) for block in header.chapters) or (0,)
        if any(start > duration for start in starts) or starts != tuple(sorted(starts)):
            raise InvalidTaf("Invalid chapter positions")
        return Timing(duration, starts)


def stage_taf(source: BinaryIO, target: Path) -> TafInfo:
    """Write to a private staging file while checking size, framing and checksum."""
    block = source.read(BLOCK)
    header = _parse_header(block)
    content = hashlib.sha256(block)
    checksum = hashlib.sha1(usedforsecurity=False)  # Legacy file format checksum only.
    page = 0
    remaining = header.length
    with target.open("xb") as out:
        out.write(block)
        while remaining:
            length = min(BLOCK, remaining)
            data = source.read(length)
            if len(data) != length:
                raise InvalidTaf("Truncated TAF payload")
            page = _pages(data, page)
            content.update(data)
            checksum.update(data)
            out.write(data)
            remaining -= length
        if source.read(1) or page < 3:
            raise InvalidTaf("Unexpected file length or missing audio pages")
        if checksum.digest() != header.digest:
            raise InvalidTaf("TAF payload checksum mismatch")
    return TafInfo(content.hexdigest(), header.id, len(header.chapters), BLOCK + header.length)
