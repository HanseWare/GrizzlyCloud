"""Exercise every CC3200 cloud request using two independent loopback mTLS legs."""

import asyncio
import ssl
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from grizzlycloud.api import create_app
from grizzlycloud.encode import encode_audio
from grizzlycloud.service import Service, TagChange
from grizzlycloud.tls import listen, server_context
from test_device_upstream import TOKEN, _taf
from test_integration import HOST, _identity, _tone

OFFICIAL = "c1d2e3f4050304e0"
ALTERNATIVE = "c1d2e3f4050104e0"
ZERO = "abcdeffedc0304e0"
LOCAL = "12345678900304e0"
SLOT = "0000000100000000"
CLOCK = b"1777777777"
SYNC = "/v1/freshness-check"
REMOTE_SETTINGS = bytes.fromhex("1007180220012800300138014002")
LOCAL_SETTINGS = bytes.fromhex("1007180020012800300138004000")
BINARY = b"synthetic response data"
UA = "TB/102030 SP/1234 HW/3456789"


def _entry(key: str) -> bytes:
    return bytes.fromhex("0a0e09" + key + "1507000000")


@dataclass
class _Lab:
    api: httpx.AsyncClient
    box: httpx.AsyncClient
    key: str
    service: Service
    logs: list[tuple[str, httpx.Headers, bytes]] = field(default_factory=list)
    status: int = 200
    audio: bytes | None = None
    pause: str | None = None
    stalled: asyncio.Event = field(default_factory=asyncio.Event)
    resume: asyncio.Event = field(default_factory=asyncio.Event)
    disconnected: asyncio.Event = field(default_factory=asyncio.Event)

    async def patch(self, **changes: bool) -> None:
        result = await self.api.patch("/api/boxes/" + self.key, json={"cloud": changes})
        assert result.status_code == 200


@pytest.fixture
async def lab(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> AsyncIterator[_Lab]:
    mode = getattr(request, "param", False)
    stream = mode is True
    server, key = _identity(tmp_path, "backend")
    device, private = _identity(tmp_path, "speaker")
    remote, private_server = _identity(tmp_path, "upstream")
    box_id = (
        "Box-"
        + x509.load_pem_x509_certificate(device.read_bytes())
        .fingerprint(hashes.SHA256())
        .hex()[:12]
    )
    service = Service(tmp_path / "data")
    await service.start()
    tls = ssl.create_default_context(cafile=str(server))
    tls.load_cert_chain(device, private)
    context = server_context(server, key, device)
    upstream = server_context(remote, private_server, device)
    lab_state: _Lab

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            head = (await reader.readuntil(b"\r\n\r\n")).decode("ascii").split("\r\n")
            method, path, _ = head[0].split()
            headers = httpx.Headers()
            for line in head[1:]:
                if line:
                    name, value = line.split(": ", 1)
                    headers[name] = value
            incoming = await reader.readexactly(int(headers.get("content-length", 0)))
            lab_state.logs.append((method + " " + path, headers, incoming))
            status = lab_state.status
            extra = ""
            data = b""
            if path == "/v1/time":
                data = CLOCK
            elif path == SYNC:
                # The unrelated mark must not reach the device.
                data = (
                    bytes.fromhex("09" + OFFICIAL + "09" + LOCAL + "09" + ALTERNATIVE)
                    + REMOTE_SETTINGS
                )
            elif "/content/" in path:
                data = lab_state.audio if lab_state.audio is not None else _taf()
                if "range" in headers:
                    start = 4096
                    extra = f"Content-Range: bytes {start}-{len(data) - 1}/{len(data)}\r\n"
                    data = data[start:]
                    if status == 200:
                        status = 206
            elif "/v1/ota/" in path:
                data = BINARY
            elif "/claim/" in path:
                if status == 200:
                    status = 204
            elif path == "/v1/cloud-reset":
                data = b"{}"
            raw = (
                f"HTTP/1.1 {status} Test\r\nContent-Type: application/octet-stream\r\n"
                f"{extra}Content-Length: {len(data)}\r\nConnection: close\r\n\r\n"
            )
            writer.write(raw.encode("ascii"))
            if "/content/" in path and lab_state.pause:
                writer.write(data[:-1])
                await writer.drain()
                lab_state.stalled.set()
                if lab_state.pause == "close":
                    try:
                        assert await asyncio.wait_for(reader.read(1), timeout=5) == b""
                    except ConnectionError:
                        pass
                    lab_state.disconnected.set()
                    return
                await asyncio.wait_for(lab_state.resume.wait(), timeout=5)
                data = data[-1:]
            writer.write(data)
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    fake = await asyncio.start_server(serve, HOST, 0, ssl=upstream)
    try:
        async with fake:
            remote_port = fake.sockets[0].getsockname()[1]
            settings = tmp_path / "routing.toml"
            settings.write_text(f"""[[route]]
box = "{box_id}"
origin = "https://{HOST}:{remote_port}"
cert = "speaker.pem"
key = "speaker.key"
trust = "upstream.pem"
start_disabled = true
stream_content = {str(stream).lower()}
progressive_cache = {str(mode == "progressive").lower()}
time = true
log = true
claim = true
content_v1 = true
content_v2 = true
all_tags = true
freshness = true
ota_check = true
ota_delivery = true
cloud_reset = true
""")
            monkeypatch.setenv("GRIZZLYCLOUD_UPSTREAM_CONFIG", str(settings))
            async with listen(service, context, HOST, 0) as listener:
                port = listener.sockets[0].getsockname()[1]  # type: ignore[attr-defined]
                transport = httpx.ASGITransport(app=create_app(service))
                auth = {"Authorization": TOKEN, "User-Agent": UA, "Cookie": "private"}
                async with (
                    httpx.AsyncClient(transport=transport, base_url="http://test") as api,
                    httpx.AsyncClient(
                        verify=tls,
                        base_url=f"https://{HOST}:{port}",
                        trust_env=False,
                        headers=auth,
                    ) as box,
                ):
                    lab_state = _Lab(api, box, box_id, service)
                    assert (await box.get("/v1/time")).content != CLOCK
                    assert not lab_state.logs
                    await lab_state.patch(enabled=True)
                    assert (await box.get("/v1/time")).content == CLOCK
                    assert lab_state.logs[0][1]["user-agent"] == UA
                    assert "authorization" not in lab_state.logs[0][1]
                    assert "cookie" not in lab_state.logs[0][1]
                    lab_state.logs.clear()
                    yield lab_state
    finally:
        await service.close()


async def test_ota_and_reset_require_explicit_double_opt_in(lab: _Lab) -> None:
    url = "/v1/ota/3?cv=1234"
    assert (await lab.box.get(url)).status_code == 304
    assert (await lab.box.post("/v1/cloud-reset")).json() == {}
    assert [row[0] for row in lab.logs] == ["GET " + url]
    assert (await lab.box.get("/v1/ota/3?cv=1&extra=1")).status_code == 304
    assert (await lab.box.post("/v1/cloud-reset", content=b"x")).status_code == 400
    assert len(lab.logs) == 1
    await lab.patch(ota_delivery=True, cloud_reset=True)
    assert (await lab.box.get(url)).content == BINARY
    assert (await lab.box.post("/v1/cloud-reset")).json() == {}
    assert lab.logs[-1][0] == "POST /v1/cloud-reset" and not lab.logs[-1][2]
    assert all("authorization" not in row[1] for row in lab.logs)
    assert not (lab.service.data_dir / "upstream-cache").exists()
    assert not list((lab.service.data_dir / "media").iterdir())
    await lab.patch(enabled=False)
    assert (await lab.box.get(url)).status_code == 304
    assert (await lab.box.post("/v1/cloud-reset")).json() == {}
    assert len(lab.logs) == 3


@pytest.mark.parametrize("lab", [False, True], indirect=True)
async def test_filtered_settings_and_local_priority(lab: _Lab) -> None:
    media = await lab.service.add_media(BytesIO(_taf()), "local")
    await lab.service.assign(LOCAL, TagChange(media_id=media.id, nocloud=True))
    assert (await lab.box.get("/v2/content/" + LOCAL)).content == _taf()
    assert (await lab.box.get("/v1/claim/" + LOCAL)).status_code == 204
    assert (await lab.box.get("/v2/content/" + ALTERNATIVE)).status_code == 404
    assert (await lab.box.get("/v1/claim/" + ALTERNATIVE)).status_code == 204
    assert (
        await lab.box.get("/v2/content/" + ZERO, headers={"Authorization": "BD " + "0" * 64})
    ).status_code == 404
    assert not lab.logs
    data = _entry(LOCAL) + _entry(ALTERNATIVE) + _entry(ZERO)
    answer = await lab.box.post(SYNC, content=data)
    assert answer.content == LOCAL_SETTINGS
    assert lab.logs[-1][2] == b""
    result = await lab.api.patch("/api/boxes/" + lab.key, json={"override_cloud": False})
    assert result.status_code == 200
    reply = await lab.box.post(SYNC, content=data + _entry(OFFICIAL))
    assert lab.logs[-1][2] == _entry(OFFICIAL)
    assert reply.content == bytes.fromhex("09" + OFFICIAL) + REMOTE_SETTINGS
    lab.status = 503
    assert (await lab.box.post(SYNC, content=data)).content == LOCAL_SETTINGS
    await lab.patch(freshness=False)
    assert (await lab.box.post(SYNC, content=data)).content == LOCAL_SETTINGS
    assert len(lab.logs) == 3


async def test_v1_v2_range_claim_and_log(lab: _Lab) -> None:
    slot = "/v1/content/" + SLOT
    assert (await lab.box.get(slot)).content == _taf()
    assert "authorization" not in lab.logs[-1][1]
    url = "/v2/content/" + OFFICIAL
    response = await lab.box.get(url, headers={"Range": "bytes=4096-", "If-Range": "7"})
    assert response.status_code == 206 and response.content == _taf()[4096:]
    assert lab.logs[-1][1]["range"] == "bytes=4096-"
    assert lab.logs[-1][1]["if-range"] == "7"
    assert lab.logs[-1][1]["authorization"] == TOKEN
    assert (await lab.api.get("/api/cache")).json()["entries"] == 1
    assert (await lab.box.get(url)).content == _taf()
    assert (await lab.api.get("/api/cache")).json()["entries"] == 2
    assert (await lab.box.get("/v1/claim/" + OFFICIAL)).status_code == 204
    assert (
        lab.logs[-1][0] == "GET /v1/claim/" + OFFICIAL and lab.logs[-1][1]["authorization"] == TOKEN
    )
    assert (await lab.box.post("/v1/log", content=b"992 (0)")).status_code == 200
    assert lab.logs[-1][2] == b"992 (0)" and "authorization" not in lab.logs[-1][1]
    await lab.patch(claim=False, log=False, content_v1=False, content_v2=False, time=False)
    lab.logs.clear()
    assert (await lab.box.get("/v1/time")).content != CLOCK
    assert (await lab.box.get("/v1/claim/" + OFFICIAL)).status_code == 204
    assert (await lab.box.post("/v1/log", content=b"private")).status_code == 200
    assert (await lab.box.get(url)).status_code == 404
    assert (await lab.box.get(slot)).status_code == 404
    assert not lab.logs


async def test_remote_errors_keep_local_paths_usable(lab: _Lab) -> None:
    lab.status = 503
    assert (await lab.box.get("/v1/time")).content.isdigit()
    assert (await lab.box.get("/v1/ota/3?cv=1")).status_code == 304
    assert (await lab.box.post("/v1/log", content=b"test")).status_code == 200
    assert (await lab.box.get("/v1/claim/" + OFFICIAL)).status_code == 204
    assert (await lab.box.post(SYNC, content=b"")).content == LOCAL_SETTINGS
    assert (await lab.box.get("/v2/content/" + OFFICIAL)).status_code == 502
    await lab.patch(cloud_reset=True)
    assert (await lab.box.post("/v1/cloud-reset")).status_code == 502
    assert sum(row[0] == "POST /v1/cloud-reset" for row in lab.logs) == 1
    assert TOKEN not in (await lab.service.state()).model_dump_json()


async def test_settings_only_and_complete_inventory(lab: _Lab) -> None:
    result = await lab.api.patch("/api/boxes/" + lab.key, json={"override_cloud": False})
    assert result.status_code == 200
    entries = b"".join(_entry(f"{n:010x}0304e0") for n in range(40)) + _entry(OFFICIAL)
    assert (await lab.box.post(SYNC, content=entries)).content == bytes.fromhex(
        "09" + OFFICIAL
    ) + REMOTE_SETTINGS
    assert lab.logs[-1][2] == entries
    await lab.patch(content_v2=False)
    assert (await lab.box.post(SYNC, content=entries)).content == REMOTE_SETTINGS
    assert lab.logs[-1][2] == b""


async def test_v1_is_limited_to_audio_slots(lab: _Lab) -> None:
    for key in ["0000000000000000", "000000010000000a", "0000000300000018"]:
        assert (await lab.box.get("/v1/content/" + key)).status_code == 200
        assert "authorization" not in lab.logs[-1][1]
    lab.logs.clear()
    for key in [ALTERNATIVE, OFFICIAL, "0000000400000000", "0000000100000019"]:
        assert (await lab.box.get("/v1/content/" + key)).status_code == 404
    assert not lab.logs


async def test_identification_uses_validated_v2_headers(
    lab: _Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    import hashlib

    calls = []
    identify = lab.service.identify

    async def observe(key: str, audio_id: int, checksum: str) -> None:
        calls.append((key, audio_id, checksum))
        await identify(key, audio_id, checksum)

    monkeypatch.setattr(lab.service, "identify", observe)
    assert (await lab.box.get("/v1/content/" + SLOT)).status_code == 200
    assert not calls
    for _ in range(2):
        assert (await lab.box.get("/v2/content/" + OFFICIAL)).content == _taf()
    checksum = hashlib.sha1(_taf()[4096:], usedforsecurity=False).hexdigest()
    assert calls == [(OFFICIAL, 7, checksum)] * 2
    assert len(lab.logs) == 2


async def test_admin_preview_does_not_open_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from grizzlycloud.device_cloud import Cloud

    service = Service(tmp_path / "data")
    await service.start()
    try:
        box = "Box-123456abcdef"
        route = f"""[[route]]
box = "{box}"
origin = "https://upstream.invalid"
cert = "missing.pem"
key = "missing.key"
trust = "missing-ca.pem"
content_v2 = true
stream_content = true
all_tags = true
cloud_reset = true
"""
        config = tmp_path / "routes.toml"
        config.write_text(route * 2)
        monkeypatch.setenv("GRIZZLYCLOUD_UPSTREAM_CONFIG", str(config))
        cloud = Cloud()
        cloud.configure(service, preview=True)
        assert not cloud.sources
        assert service.boxes.cloud_limits[box]["cloud_reset"]
        assert service.boxes.cloud_defaults[box]["enabled"]
        assert not service.boxes.cloud_defaults[box]["cloud_reset"]
        assert "stream_content" not in service.boxes.cloud_limits[box]
        assert not service.boxes.diagnostics.cloud_enabled
        with pytest.raises(FileNotFoundError):
            cloud.configure(service)
        config.write_text(route + route.replace("stream_content = true", "stream_content = false"))
        with pytest.raises(ValueError, match="consistent upstream policy"):
            cloud.configure(service, preview=True)
    finally:
        await service.close()


@pytest.fixture
def encoded(tmp_path: Path) -> bytes:
    output = BytesIO()
    encode_audio(BytesIO(_tone(tmp_path / "tone.wav")), output, ".wav")
    assert len(output.getvalue()) > 8192
    return output.getvalue()


@pytest.mark.parametrize("lab", ["progressive"], indirect=True)
async def test_progressive_playback_and_offline_resume(lab: _Lab, encoded: bytes) -> None:
    url = "/v2/content/" + OFFICIAL
    directory = lab.service.data_dir / "upstream-cache"
    lab.audio = encoded
    lab.pause = "last_byte"
    try:
        async with asyncio.timeout(5), lab.box.stream("GET", url) as reply:
            assert reply.status_code == 200 and int(reply.headers["content-length"]) == len(encoded)
            chunks = reply.aiter_raw(4096)
            first = (await anext(chunks)) + (await anext(chunks))
            assert lab.stalled.is_set() and first == encoded[:8192]
            assert list(directory.glob("*.part")) and not list(directory.glob("*.taf"))
            lab.resume.set()
            assert first + b"".join([chunk async for chunk in chunks]) == encoded
    finally:
        lab.resume.set()
    lab.pause = None
    lab.status = 503
    resume = await lab.box.get(url, headers={"Range": "bytes=4096-"})
    assert resume.status_code == 206 and resume.content == encoded[4096:]
    assert len(lab.logs) == 1
    assert [path.read_bytes() for path in directory.glob("*.taf")] == [encoded]
    assert not list(directory.glob("*.part"))
    await lab.patch(enabled=False)
    assert (await lab.box.get(url)).status_code == 404
    assert len(lab.logs) == 1


@pytest.mark.parametrize("lab", [True], indirect=True)
async def test_direct_audio_reaches_device_before_upstream_finishes(
    lab: _Lab, encoded: bytes
) -> None:
    lab.audio = encoded
    lab.pause = "last_byte"
    url = "/v2/content/" + OFFICIAL
    try:
        async with asyncio.timeout(4), lab.box.stream("GET", url) as reply:
            assert reply.status_code == 200 and int(reply.headers["content-length"]) == len(encoded)
            chunks = reply.aiter_raw(4096)
            first = (await anext(chunks)) + (await anext(chunks))
            assert lab.stalled.is_set() and not lab.resume.is_set()
            assert first == encoded[:8192]
            lab.resume.set()
            assert first + b"".join([chunk async for chunk in chunks]) == encoded
    finally:
        lab.resume.set()
    lab.pause = None
    assert (await lab.box.get(url, headers={"Range": "bytes=4096-"})).content == encoded[4096:]
    assert (await lab.box.get("/v1/content/" + SLOT)).content == encoded
    assert len(lab.logs) == 3
    assert (await lab.api.get("/api/cache")).json()["entries"] == 0
    assert not (lab.service.data_dir / "upstream-cache").exists()
    lab.status = 503
    assert (await lab.box.get(url)).status_code == 502
    await lab.patch(enabled=False)
    assert (await lab.box.get(url)).status_code == 404
    assert len(lab.logs) == 4


@pytest.mark.parametrize("lab", [True], indirect=True)
async def test_direct_audio_rejects_bad_headers_and_withholds_bad_end(
    lab: _Lab, encoded: bytes
) -> None:
    url = "/v2/content/" + OFFICIAL
    for malformed in (bytes(4096) + encoded[4096:], encoded[:-1]):
        lab.audio = malformed
        assert (await lab.box.get(url)).status_code == 502
    lab.audio = encoded[:-1] + bytes([encoded[-1] ^ 1])
    received = bytearray()
    async with lab.box.stream("GET", url) as reply:
        assert reply.status_code == 200
        with pytest.raises((httpx.RemoteProtocolError, httpx.ReadError)):
            async for chunk in reply.aiter_raw():
                received.extend(chunk)
    assert 4096 <= len(received) < len(encoded)
    assert received == encoded[: len(received)] and len(received) % 4096 == 0
    assert not (lab.service.data_dir / "upstream-cache").exists()
    assert (await lab.box.get("/v1/time")).content == CLOCK


@pytest.mark.parametrize("lab", [True], indirect=True)
async def test_aborted_device_closes_direct_upstream(lab: _Lab, encoded: bytes) -> None:
    lab.audio = encoded
    lab.pause = "close"
    async with lab.box.stream("GET", "/v2/content/" + OFFICIAL) as reply:
        assert await anext(reply.aiter_raw(4096)) == encoded[:4096]
    await asyncio.wait_for(lab.disconnected.wait(), timeout=4)
    assert not (lab.service.data_dir / "upstream-cache").exists()
    assert (await lab.box.get("/v1/time")).content == CLOCK


@pytest.mark.parametrize("lab", ["progressive", True], indirect=True)
async def test_one_shot_disconnect_retry_and_requeue(lab: _Lab, encoded: bytes) -> None:
    url = "/v2/content/" + OFFICIAL
    status = f"/api/tags/{OFFICIAL}/redownloads"
    action = f"{status}/{lab.key}"
    await lab.service.observe(OFFICIAL)
    assert (await lab.api.put(action)).json()["pending"]
    lab.audio = encoded
    lab.pause = "close"
    async with lab.box.stream("GET", url) as reply:
        assert await anext(reply.aiter_raw(4096)) == encoded[:4096]
    await asyncio.wait_for(lab.disconnected.wait(), timeout=4)
    assert (await lab.api.get(status)).json()[0]["pending"]

    # Finish a transfer that was already in flight when the user queued a new one.
    lab.pause = "last_byte"
    lab.stalled.clear()
    try:
        async with asyncio.timeout(5), lab.box.stream("GET", url) as reply:
            assert reply.status_code == 200
            await lab.stalled.wait()
            assert not (await lab.api.delete(action)).json()["pending"]
            assert (await lab.api.put(action)).json()["pending"]
            lab.resume.set()
            assert await reply.aread() == encoded
    finally:
        lab.resume.set()
    lab.pause = None
    # The next request on this connection follows the completed response.
    assert (await lab.box.get("/v1/time")).content == CLOCK
    assert (await lab.api.get(status)).json()[0]["pending"]
    lab.audio = _taf()
    assert (await lab.box.get(url)).content == lab.audio
    async with asyncio.timeout(4):
        while (await lab.api.get(status)).json()[0]["pending"]:
            await asyncio.sleep(0.02)
    assert len([item for item in lab.logs if item[0] == "GET " + url]) == 3
    assert sum(e.kind == "redownload.sent" for e in (await lab.service.state()).events) == 1
