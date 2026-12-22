"""Check raw bytes and file layout that lenient desktop clients would not notice."""

import asyncio
import io
import ssl
from pathlib import Path

from grizzlycloud.encode import encode_path
from grizzlycloud.service import Service, TagChange
from grizzlycloud.tls import listen, server_context
from test_integration import HOST, RUID, _identity, _tone


async def test_response_headers_on_the_wire(tmp_path: Path) -> None:
    cert, key = _identity(tmp_path, "server")
    device, device_key = _identity(tmp_path, "speaker")
    client = ssl.create_default_context(cafile=str(cert))
    client.maximum_version = ssl.TLSVersion.TLSv1_2
    client.load_cert_chain(device, device_key)
    service = Service(tmp_path)
    await service.start()
    try:
        media = await service.add_media(io.BytesIO(_tone(tmp_path / "a.wav")), "a", ".wav")
        await service.assign(RUID, TagChange(media_id=media.id))
        async with listen(service, server_context(cert, key, device), HOST, 0) as listener:
            port = listener.sockets[0].getsockname()[1]  # type: ignore[attr-defined]
            reader, writer = await asyncio.open_connection(HOST, port, ssl=client)

            async def get(path: str, extra: str = "") -> tuple[list[bytes], bytes]:
                writer.write(f"GET {path} HTTP/1.1\r\nHost: box\r\n{extra}\r\n".encode())
                head = (await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)).split(b"\r\n")
                size = next(int(h[16:]) for h in head if h.startswith(b"Content-Length: "))
                return head, await asyncio.wait_for(reader.readexactly(size), 5)

            token = "Authorization: BD " + "0" * 64 + "\r\n"
            clock, now = await get("/v1/time")
            assert now.isdigit() and b"Connection: keep-alive" in clock
            head, body = await get("/v2/content/" + RUID, token)
            assert head[0] == b"HTTP/1.1 200 OK" and len(body) == media.size
            assert b"Connection: keep-alive" in head
            names = [line.split(b":")[0] for line in head[1:] if line]
            assert all(name == name.title() for name in names)
            assert not {b"Etag", b"Last-Modified"} & set(names)
            last, _ = await get("/v1/time", "Connection: close\r\n")
            assert [h.lower() for h in last if h.lower().startswith(b"connection")] == [
                b"connection: close"
            ]
            writer.close()
    finally:
        await service.close()


def test_first_audio_page_offset(tmp_path: Path) -> None:
    source = tmp_path / "a.wav"
    _tone(source)
    with (tmp_path / "a.taf").open("w+b") as target:
        encode_path(source, target)
        target.seek(0)
        payload = target.read()[4096:]
    assert payload[0x200:0x204] == payload[0x1000:0x1004] == b"OggS"
    assert payload[0x212:0x216] == b"\x02\0\0\0"
