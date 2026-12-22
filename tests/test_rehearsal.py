"""Rehearse the physical acceptance sequence with two real loopback TLS connections."""

import asyncio
import ssl
import subprocess
from pathlib import Path

import httpx
import imageio_ffmpeg  # type: ignore[import-untyped]
from grizzlycloud.api import create_app
from grizzlycloud.service import Service
from grizzlycloud.tls import listen, server_context
from test_integration import HOST, RUID, _identity

from lab.playback import cursor, inspect_attempts, write_tone


async def test_soundcheck_to_correlated_events(tmp_path: Path) -> None:
    cert, key = _identity(tmp_path, "server")
    device, client_key = _identity(tmp_path, "speaker")
    client = ssl.create_default_context(cafile=str(cert))
    client.maximum_version = ssl.TLSVersion.TLSv1_2
    client.load_cert_chain(device, client_key)
    library = Service(tmp_path)
    await library.start()
    try:
        tone = tmp_path / "soundcheck.wav"
        write_tone(tone, 1)
        async with httpx.AsyncClient(
            base_url="http://localhost", transport=httpx.ASGITransport(app=create_app(library))
        ) as api:
            job = (
                await api.post("/api/jobs/upload", files={"file": (tone.name, tone.read_bytes())})
            ).json()
            async with asyncio.timeout(15):
                while job["status"] in {"queued", "running"}:
                    await asyncio.sleep(0.05)
                    job = (await api.get("/api/jobs/" + job["id"])).json()
            assert job["status"] == "completed"
            tag = await api.put("/api/tags/" + RUID, json={"media_id": job["media_id"]})
            assert tag.json()["uid"] == "89ABCDEFFE98ABCD"
            media = await library.resolve(RUID)
            assert media
        marker = cursor(tmp_path)
        async with listen(library, server_context(cert, key, device), HOST, 0) as listener:
            port = listener.sockets[0].getsockname()[1]  # type: ignore[attr-defined]
            _, writer = await asyncio.open_connection(HOST, port, ssl=client)
            try:
                async with (
                    library.subscribe() as queue,
                    httpx.AsyncClient(
                        base_url=f"https://{HOST}:{port}", verify=client, trust_env=False
                    ) as speaker,
                ):

                    async def report(payload: bytes, kind: str) -> None:
                        writer.write(len(payload).to_bytes(4, "big") + payload)
                        await writer.drain()
                        async with asyncio.timeout(5):
                            while (event := await queue.get()).kind != kind:
                                pass
                            assert event.ruid == RUID and event.media_id == media.id

                    await speaker.get("/v1/time")
                    inventory = bytes.fromhex("0a0e09" + RUID + "1500000000")
                    fresh = await speaker.post("/v1/freshness-check", content=inventory)
                    assert fresh.content.startswith(bytes.fromhex("09" + RUID))
                    await report(
                        bytes.fromhex(
                            "12 1c 09 0100000000000000 10 01 18 00 20 0f 28 b343 32 08 fe98abcd89abcdef"
                        ),
                        "tag.valid",
                    )
                    reply = await speaker.get(
                        "/v2/content/" + RUID, headers={"Authorization": "BD " + "0" * 64}
                    )
                    assert reply.status_code == 200 and reply.content == media.path.read_bytes()
                    pcm = await asyncio.to_thread(
                        subprocess.check_output,
                        [
                            imageio_ffmpeg.get_ffmpeg_exe(),
                            "-v",
                            "error",
                            "-xerror",
                            "-i",
                            "pipe:0",
                            "-f",
                            "s16le",
                            "pipe:1",
                        ],
                        input=reply.content[4096:],
                    )
                    assert len(pcm) == 5 * 48000 * 2 * 2 and any(pcm)
                    # Only the test peer supplies these frames. The server cannot infer them.
                    prefix = bytes.fromhex(
                        "12 18 09 0100000000000000 10 01 18 00 20 14 28 9335 32 04"
                    )
                    await report(prefix + media.audio_id.to_bytes(4, "little"), "playback.audio_id")
                    await report(bytes.fromhex("1a 07 0d 01000000 10 0c"), "playback.started")
                    evidence = inspect_attempts(tmp_path, marker, RUID)
                    assert evidence["Full local response + playback start + matching audio ID"] == 1
            finally:
                writer.close()
                await writer.wait_closed()
    finally:
        await library.close()
