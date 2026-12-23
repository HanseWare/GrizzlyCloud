"""Convert a local audio upload to a block-aligned TAF with seekable chapters."""

import hashlib
import re
import shutil
import struct
import subprocess
import tempfile
import time
import zlib
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import BinaryIO, NamedTuple

import imageio_ffmpeg  # type: ignore[import-untyped]

from .taf import BLOCK, MAX_SIZE, InvalidTaf, build_header, timing

_DEMUXERS = {
    ".mp3": "mp3",
    ".flac": "flac",
    ".m4a": "mov",
    ".m4b": "mov",
    ".ogg": "ogg",
    ".opus": "ogg",
    ".wav": "wav",
}
_VENDOR = b"GrizzlyCloud"
_MAX_METADATA = 1024 * 1024
_REVERSE = bytes(int(f"{n:08b}"[::-1], 2) for n in range(256))


def _page(packets: list[bytes], serial: int, sequence: int, granule: int, flags: int = 0) -> bytes:
    """Build a page from whole Opus packets. No continued packets are needed."""
    lacing = b"".join(b"\xff" * (len(p) // 255) + bytes([len(p) % 255]) for p in packets)
    head = struct.pack("<4sBBQIIIB", b"OggS", 0, flags, granule, serial, sequence, 0, len(lacing))
    page = head + lacing + b"".join(packets)
    # Ogg CRC uses non-reflected bytes with no initial/final XOR.
    crc = zlib.crc32(page.translate(_REVERSE), 0xFFFFFFFF) ^ 0xFFFFFFFF
    return page[:22] + crc.to_bytes(4, "big").translate(_REVERSE) + page[26:]


def _pad(packet: bytes, size: int) -> bytes:
    """Grow a single-frame packet with standard Opus padding (RFC 6716, section 3.2.5)."""
    fill = size - len(packet) - 2
    if packet[0] & 3 or not 0 <= fill < 255:
        raise InvalidTaf("Cannot pad Opus packet")
    return bytes([packet[0] | 3, 0x41, fill]) + packet[1:] + bytes(fill)


class _Layout(NamedTuple):
    frames: int
    last_packet: int


def _layout(bitrate: int, first: bool) -> _Layout:
    """Fill one block exactly, including the Ogg lacing bytes and first-page headers."""
    if bitrate not in (64000, 96000, 124400, 128000):
        raise InvalidTaf("Unsupported Opus bitrate")
    packet = bitrate // 400  # 20 ms CBR packets
    cost = packet + 1 + packet // 255
    space = BLOCK - 27 - (512 if first else 0)
    frames, unused = divmod(space, cost)
    # A full 255-byte lace plus its descriptor consumes 256 bytes.
    remaining = cost + unused
    last = remaining - 1 - remaining // 256
    if last + 1 + last // 255 != remaining:
        raise InvalidTaf("Invalid Opus page layout")
    return _Layout(frames, last)


def _audio_pages(ogg: BinaryIO, serial: int, bitrate: int) -> Iterator[bytes]:
    layout = _layout(bitrate, True)
    regular = _layout(bitrate, False)
    batch: list[bytes] = []
    seq, samples = 2, 0
    source_page = 0
    while head := ogg.read(27):
        if len(head) != 27 or head[:5] != b"OggS\0" or head[5] & 1:
            raise InvalidTaf("Unexpected FFmpeg page")
        segments = ogg.read(head[26])
        if not segments or len(segments) != head[26] or segments[-1] == 255:
            raise InvalidTaf("Incomplete Ogg page")
        length = 0
        for index, n in enumerate(segments):
            length += n
            if n == 255:
                continue
            packet = ogg.read(length)
            if len(packet) != length:
                raise InvalidTaf("Incomplete Opus packet")
            length = 0
            if source_page < 2:
                if source_page == 0:
                    if len(packet) != 19 or not packet.startswith(b"OpusHead"):
                        raise InvalidTaf("Expected stereo Opus")
                    yield _page([packet], serial, 0, 0, 2)
                    # Zero-padded comment header. 47 + 465 bytes put the first audio page
                    # at 0x200, as in files known to play on the CC3200.
                    tags = b"OpusTags" + struct.pack("<I", len(_VENDOR)) + _VENDOR + bytes(4)
                    yield _page([tags.ljust(436, b"\0")], serial, 1, 0)
                continue
            if len(packet) != bitrate // 400:
                raise InvalidTaf("Unexpected Opus bitrate")
            batch.append(packet)
            samples += 960
            final = bool(head[5] & 4) and index == len(segments) - 1
            if len(batch) == layout.frames and layout.last_packet != len(packet):
                batch[-1] = _pad(batch[-1], layout.last_packet)
            if len(batch) == layout.frames or final:
                end = int.from_bytes(head[6:14], "little") if final else samples
                yield _page(batch, serial, seq, end, 4 if final else 0)
                if final:
                    return
                seq += 1
                batch, layout = [], regular
        source_page += 1
    raise InvalidTaf("Missing end of audio")


def _count_blocks(ogg: Path, bitrate: int) -> int:
    """Derive the number of audio blocks from the granule position of the last page."""
    with ogg.open("rb") as stream:
        stream.seek(max(0, ogg.stat().st_size - 65536))
        tail = stream.read()
    position = tail.rfind(b"OggS\0")
    if position < 0 or len(tail) < position + 14:
        raise InvalidTaf("Missing end of audio")
    samples = int.from_bytes(tail[position + 6 : position + 14], "little")
    rest = samples - _layout(bitrate, True).frames * 960
    regular = _layout(bitrate, False).frames * 960
    return 1 + max(0, rest + regular - 1) // regular


Progress = Callable[[int], None]


def _ignore(progress: int) -> None:
    pass


def _run(arguments: list[str], ogg: Path, duration: float, report: Progress, bitrate: int) -> None:
    """Poll a bounded local process so a caller can cancel work between checkpoints."""
    command = [
        imageio_ffmpeg.get_ffmpeg_exe(),
        "-nostdin",
        "-v",
        "error",
        "-xerror",
        *arguments,
        "-map_metadata",
        "-1",
        "-vn",
        "-ac",
        "2",
        "-ar",
        "48000",
        "-c:a",
        "libopus",
        "-frame_duration",
        "20",
        "-b:a",
        str(bitrate),
        "-vbr",
        "off",
        "-fs",
        str(MAX_SIZE),
        "-f",
        "ogg",
        str(ogg),
    ]
    report(5)
    try:
        deadline = time.monotonic() + 1800
        with subprocess.Popen(
            command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        ) as child:
            try:
                while child.poll() is None:
                    if time.monotonic() > deadline:
                        raise InvalidTaf("Audio conversion timed out")
                    length = ogg.stat().st_size if ogg.exists() else 0
                    fraction = length / (duration * bitrate / 8) if duration > 0 else 0
                    report(5 + int(min(1, fraction) * 70))
                    try:
                        child.wait(timeout=0.2)
                    except subprocess.TimeoutExpired:
                        pass
                if child.returncode:
                    raise InvalidTaf("Audio conversion failed")
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()
    except OSError as exc:
        raise InvalidTaf("Unable to run the local audio encoder") from exc
    if ogg.stat().st_size >= MAX_SIZE:
        raise InvalidTaf("Encoded file exceeds 512 MiB")
    report(75)


def _wrap(
    ogg: Path,
    target: BinaryIO,
    digest: bytes,
    chapters: tuple[int, ...],
    report: Progress,
    bitrate: int,
) -> None:
    # Give files in the corrected page layout a new audio ID, so speakers fetch them again.
    if bitrate != 124400:
        digest += bitrate.to_bytes(4, "big")
    digest = hashlib.sha256(b"layout-0x200" + digest).digest()
    serial = 0x10000000 | (int.from_bytes(digest[:4], "big") & 0x0FFFFFFF)
    length = max(1, ogg.stat().st_size)
    sha = hashlib.sha1(usedforsecurity=False)
    target.write(bytes(BLOCK))
    with ogg.open("rb") as encoded:
        for index, page in enumerate(_audio_pages(encoded, serial, bitrate)):
            if not index and len(chapters) > 1 and int.from_bytes(page[38:40], "little") != 312:
                raise InvalidTaf("Unexpected Opus pre-skip for block-aligned chapters")
            target.write(page)
            sha.update(page)
            if target.tell() > MAX_SIZE:
                raise InvalidTaf("Encoded file exceeds 512 MiB")
            if index % 64 == 0:
                report(75 + int(22 * encoded.tell() / length))
    size = target.tell() - BLOCK
    if chapters[-1] * BLOCK >= size:
        raise InvalidTaf("Missing final chapter")
    target.seek(0)
    target.write(build_header(serial, size, sha.digest(), chapters))
    target.seek(0)
    report(98)


def _input(source: Path) -> list[str]:
    demuxer = _DEMUXERS.get(source.suffix.lower())
    if not demuxer:
        raise InvalidTaf("Unsupported audio type")
    if source.is_symlink() or not source.is_file():
        raise InvalidTaf("Expected a regular media file")
    # Reject playlist/container auto-detection. MOV must never follow external data references.
    args = ["-protocol_whitelist", "file", "-f", demuxer]
    if demuxer == "mov":
        args += ["-enable_drefs", "0", "-use_absolute_path", "0"]
    return [*args, "-i", str(source)]


class Mark(NamedTuple):
    """A chapter of the source file, in milliseconds from its start."""

    start: int
    title: str


def read_chapters(source: Path) -> list[Mark]:
    """Read embedded MP3 or MP4 chapters. Unusable lists count as no chapters."""
    command = [imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-v", "error", *_input(source)]
    # Metadata only. The audio itself is neither decoded nor copied.
    command += ["-map_chapters", "0", "-f", "ffmetadata"]
    try:
        # The converter in the container image supports files only, no pipes.
        with tempfile.TemporaryDirectory(prefix="grizzlycloud-") as work:
            output = Path(work) / "chapters.txt"
            subprocess.run(
                [*command, str(output)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=60,
                check=True,
            )
            with output.open("rb") as stream:
                text = stream.read(_MAX_METADATA + 1)
    except (OSError, subprocess.SubprocessError):
        return []
    if len(text) > _MAX_METADATA:
        return []
    marks = []
    for block in text.decode("utf-8", "replace").split("[CHAPTER]\n")[1:]:
        # A backslash protects line breaks and separators inside a value.
        lines = re.findall(r"((?:\\.|[^\\\n])*)(?:\n|$)", block, flags=re.DOTALL)
        fields = dict(line.split("=", 1) for line in lines if "=" in line)
        try:
            top, bottom = map(int, fields["TIMEBASE"].split("/"))
            start = int(fields["START"]) * top * 1000 // bottom
        except (KeyError, ValueError, ZeroDivisionError):
            return []
        title = re.sub(r"\\(.)", r"\1", fields.get("title", ""), flags=re.DOTALL)
        marks.append(Mark(start, " ".join(title.split())[:180]))
    return marks if 2 <= len(marks) <= 99 else []


def _aligned(marks: list[Mark], bitrate: int, blocks: int) -> list[tuple[int, Mark]]:
    """Move each chapter to the block that contains its start.

    A block holds about a quarter of a second at the default bitrate, so a chapter
    can start slightly early. The audio itself stays continuous.
    """
    first = _layout(bitrate, True).frames * 960 - 312
    regular = _layout(bitrate, False).frames * 960
    result: list[tuple[int, Mark]] = []
    for mark in sorted(marks, key=lambda item: item.start):
        sample = mark.start * 48
        # The beginning of the file always belongs to the first chapter.
        block = 0 if not result or sample < first else 1 + (sample - first) // regular
        if block < blocks and (not result or block > result[-1][0]):
            result.append((block, mark))
    return result


def encode_path(
    source: Path,
    target: BinaryIO,
    *,
    report: Progress = _ignore,
    duration: float = 0,
    limit_seconds: int | None = None,
    bitrate: int = 124400,
    marks: list[Mark] | None = None,
) -> list[str]:
    """Encode one file and return the titles of its chapters, or none for a single chapter."""
    _layout(bitrate, True)
    args = [*_input(source), "-map", "0:a:0"]
    if limit_seconds is not None:
        args += ["-t", str(limit_seconds)]
    with source.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256")
    if limit_seconds is not None:
        digest.update(str(limit_seconds).encode())
    with tempfile.TemporaryDirectory(prefix="grizzlycloud-") as work:
        ogg = Path(work) / "encoded.ogg"
        _run([*args, "-map_chapters", "-1"], ogg, duration, report, bitrate)
        # Every audio page fills one block, except for the last one.
        found = _aligned(marks or [], bitrate, _count_blocks(ogg, bitrate)) if marks else []
        if len(found) < 2:
            _wrap(ogg, target, digest.digest(), (0,), report, bitrate)
            return []
        starts = tuple(block for block, _ in found)
        # The same audio with other chapters is another file, so it needs its own audio ID.
        digest.update(b"chapters" + ",".join(map(str, starts)).encode())
        _wrap(ogg, target, digest.digest(), starts, report, bitrate)
        return [mark.title or f"Chapter {i}" for i, (_, mark) in enumerate(found, start=1)]


def encode_audio(source: BinaryIO, target: BinaryIO, extension: str, bitrate: int = 124400) -> None:
    """Retain the synchronous service API for direct library imports."""
    if extension not in _DEMUXERS:
        raise InvalidTaf("Unsupported audio type")
    with tempfile.TemporaryDirectory(prefix="grizzlycloud-") as work:
        original = Path(work) / ("input" + extension)
        with original.open("wb") as stream:
            shutil.copyfileobj(source, stream)
        encode_path(original, target, bitrate=bitrate)


def compile_tracks(
    paths: list[Path],
    target: BinaryIO,
    identity: bytes,
    report: Progress = _ignore,
    *,
    bitrate: int = 124400,
) -> None:
    """Compile one continuous Opus stream with each new track on a 4 KiB boundary.

    At the default bitrate the first block holds eleven frames and later blocks thirteen.
    The Opus pre-skip (312 samples for this encoder) applies only to the first block.
    Pad each non-final track to the next boundary with less than one block of silence.
    """
    if not 1 <= len(paths) <= 99:
        raise InvalidTaf("Expected between one and 99 tracks")
    first_samples = _layout(bitrate, True).frames * 960 - 312
    block_samples = _layout(bitrate, False).frames * 960
    chapters, args, filters = [0], [], []
    total = 0
    for i, path in enumerate(paths):
        samples = timing(path).duration
        if samples <= 0:
            raise InvalidTaf("Cannot determine source track duration")
        args += [
            "-protocol_whitelist",
            "file",
            "-skip_initial_bytes",
            str(BLOCK),
            "-f",
            "ogg",
            "-i",
            str(path),
        ]
        chain = (
            f"[{i}:a:0]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,"
            "asetpts=N/SR/TB"
        )
        if i < len(paths) - 1:
            first = first_samples if i == 0 else 0
            additional = max(0, samples - first + block_samples - 1) // block_samples
            chapters.append(chapters[-1] + int(i == 0) + additional)
            samples = first + additional * block_samples
            chain += f",apad=whole_len={samples},atrim=end_sample={samples}"
        total += samples
        filters.append(chain + f"[track{i}]")
    if total * bitrate > (MAX_SIZE - BLOCK) * 48000 * 8:
        raise InvalidTaf("Compilation would exceed 512 MiB")
    inputs = "".join(f"[track{i}]" for i in range(len(paths)))
    filters.append(f"{inputs}concat=n={len(paths)}:v=0:a=1[out]")
    digest = hashlib.sha256(identity).digest()
    with tempfile.TemporaryDirectory(prefix="grizzlycloud-") as work:
        script = Path(work) / "tracks.txt"
        script.write_text(";".join(filters), encoding="ascii")
        ogg = Path(work) / "encoded.ogg"
        # Script files keep a 99-track command below the Windows command length limit.
        major = imageio_ffmpeg.get_ffmpeg_version().split(".", 1)[0]
        option = (
            "-filter_complex_script" if major.isdigit() and int(major) < 7 else "-/filter_complex"
        )
        _run([*args, option, str(script), "-map", "[out]"], ogg, total / 48000, report, bitrate)
        _wrap(ogg, target, digest, tuple(chapters), report, bitrate)
