"""Exercise the actual container converter with disposable local audio files."""

import argparse
import subprocess
import tempfile
from pathlib import Path


def generate(folder: Path) -> None:
    """Use the full development converter only to create synthetic input."""
    import imageio_ffmpeg  # type: ignore[import-untyped]

    folder.mkdir(parents=True, exist_ok=True)
    for ext, codec in [
        ("wav", "pcm_s16le"),
        ("mp3", "libmp3lame"),
        ("flac", "flac"),
        ("m4a", "aac"),
        ("ogg", "libvorbis"),
        ("opus", "libopus"),
    ]:
        subprocess.run(
            [
                imageio_ffmpeg.get_ffmpeg_exe(),
                "-nostdin",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:sample_rate=44100:duration=1",
                "-c:a",
                codec,
                "-n",
                str(folder / f"tone.{ext}"),
            ],
            check=True,
        )


def verify(folder: Path) -> None:
    import imageio_ffmpeg  # type: ignore[import-untyped]
    from grizzlycloud.encode import compile_tracks, encode_path
    from grizzlycloud.taf import timing

    binary = imageio_ffmpeg.get_ffmpeg_exe()
    assert binary == "/usr/local/bin/ffmpeg"
    print("Standalone FFmpeg", imageio_ffmpeg.get_ffmpeg_version())
    sources = "/usr/share/grizzlycloud/audio-sources"
    subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=sources, check=True)
    subprocess.run(["sha256sum", "-c", "BINARY.sha256"], cwd=sources, check=True)
    with tempfile.TemporaryDirectory() as work:
        tracks = []
        for ext in ["wav", "mp3", "flac", "m4a", "ogg", "opus"]:
            target = Path(work) / f"{ext}.taf"
            with target.open("w+b") as output:
                encode_path(folder / f"tone.{ext}", output)
            assert 40000 < timing(target).duration < 60000, ext
            tracks.append(target)
            print("Converted", ext)
        playlist = Path(work) / "playlist.taf"
        with playlist.open("w+b") as output:
            compile_tracks(tracks, output, b"synthetic playlist")
        assert 6 * 40000 < timing(playlist).duration < 9 * 48000
        print("Compiled six tracks")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--generate", action="store_true")
    args = parser.parse_args()
    (generate if args.generate else verify)(args.folder)
