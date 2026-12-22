"""Private V1 store tests with inert bytes and ASGI transports on both sides."""

import hashlib
import os
import ssl
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI, Request, Response
from grizzlycloud import device_cloud, device_firmware
from grizzlycloud.api import create_app
from grizzlycloud.device import create_device_app
from grizzlycloud.service import Service
from httpx import ASGITransport, AsyncClient

BOX = "Box-000000000001"
IDENTITY = "synthetic-identity"
DATA = b"fixture only, no executable code"
DIGEST = hashlib.sha256(DATA).hexdigest()
REQUEST = "/v1/ota/3?cv=100"


@pytest.mark.parametrize("source", ["local", "cache"])
async def test_private_ota(source: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = tmp_path / "policy.toml"
    config.write_text(
        f"""
[[route]]
box = "{BOX}"
origin = "https://upstream.invalid"
cert = "unused"
key = "unused"
trust = "unused"
ota_check = true
ota_delivery = true
cache_seconds = 60
ota_images = [{{slot=3, current=100, version=101, source="{source}", sha256="{DIGEST}"}}]
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("GRIZZLYCLOUD_UPSTREAM_CONFIG", str(config))
    monkeypatch.setattr(
        device_cloud, "_context", lambda *_: (ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT), IDENTITY)
    )
    remote = FastAPI()
    requests: list[str] = []
    body = DATA
    kind = "application/octet-stream"

    @remote.get("/v1/ota/3")
    async def provide(request: Request) -> Response:
        requests.append(request.url.query)
        return Response(body, media_type=kind)

    def fake_client(*args: object, **kwargs: object) -> AsyncClient:
        assert source == "cache", "Local delivery must never open the upstream"
        return AsyncClient(transport=ASGITransport(app=remote), base_url="https://upstream.invalid")

    monkeypatch.setattr(device_cloud.Cloud, "client", fake_client)
    service = Service(tmp_path)
    await service.start()
    try:
        app = create_device_app(service)
        await service.record("box.seen", box=BOX)
        presented = IDENTITY

        async def authenticated(scope: Any, receive: Any, send: Any) -> None:
            scope["state"] = {"box_id": BOX, "device_key": presented}
            await app(scope, receive, send)

        async with (
            AsyncClient(
                transport=ASGITransport(app=authenticated), base_url="https://box.invalid"
            ) as device,
            AsyncClient(
                transport=ASGITransport(app=create_app(service)), base_url="http://admin.invalid"
            ) as admin,
        ):
            profile = "/api/boxes/" + BOX
            assert (await device.get(REQUEST)).status_code == 304
            assert not (tmp_path / "firmware-v1").exists()
            assert not requests
            consent = await admin.patch(profile, json={"cloud": {"ota_delivery": True}})
            assert consent.status_code == 200 and DIGEST not in consent.text
            for path in ["/v1/ota/4?cv=100", "/v1/ota/3?cv=101", REQUEST + "&x=1", "/v1/ota/3"]:
                assert (await device.get(path)).status_code == 304
            assert (await device.get(REQUEST, headers={"Range": "bytes=0-4"})).status_code == 304
            presented = "different"
            assert (await device.get(REQUEST)).status_code == 304
            presented = IDENTITY
            service.boxes.cloud_limits[BOX]["ota_delivery"] = False
            assert (await device.get(REQUEST)).status_code == 304
            service.boxes.cloud_limits[BOX]["ota_delivery"] = True
            assert not requests
            folder = tmp_path / "firmware-v1"
            if source == "local":
                assert (await device.get(REQUEST)).status_code == 304
                device_firmware.store(tmp_path, DIGEST + ".bin", DATA, DIGEST)
            result = await device.get(REQUEST)
            assert result.status_code == 200 and result.content == DATA
            assert result.headers["content-type"] == "application/octet-stream"
            assert (await device.get(REQUEST)).content == DATA
            assert requests == (["cv=100"] if source == "cache" else [])
            file = next(folder.iterdir())
            assert file.read_bytes() == DATA
            if source == "cache":
                old = time.time() - 120
                os.utime(file, (old, old))
                kind = "text/html"
                assert (await device.get(REQUEST)).status_code == 304
                kind = "application/octet-stream"
                assert (await device.get(REQUEST)).content == DATA
                assert len(requests) == 3
            file.write_bytes(b"x" * len(DATA))
            body = b"wrong bytes"
            assert (await device.get(REQUEST)).status_code == 304
            assert file.read_bytes() == b"x" * len(DATA)
            body = DATA
            file.write_bytes(DATA)
            await admin.patch(profile, json={"cloud": {"enabled": False}})
            await admin.patch(profile, json={"cloud": {"enabled": True}})
            assert (await device.get(REQUEST)).status_code == 304
            assert not (await service.state()).media
    finally:
        await service.close()


def test_private_storage_rejects_bad_input(tmp_path: Path) -> None:
    for name in ["../escape.bin", "bad.bin", "sensitive.pem"]:
        with pytest.raises(OSError):
            device_firmware.store(tmp_path, name, DATA, DIGEST)
        with pytest.raises(OSError):
            device_firmware.load(tmp_path, name, DIGEST, None)
    with pytest.raises(OSError):
        device_firmware.store(tmp_path, DIGEST + ".bin", b"wrong", DIGEST)
    assert not list(tmp_path.iterdir())
    valid = {"slot": 3, "current": 42, "version": 43, "source": "local", "sha256": DIGEST}
    for key, value in [
        ("slot", 7),
        ("current", -1),
        ("version", 42),
        ("source", "url"),
        ("sha256", "bad"),
    ]:
        with pytest.raises(ValueError):
            device_firmware.Image.model_validate({**valid, key: value})
    route = device_cloud._Route.model_validate(
        {
            "box": BOX,
            "origin": "https://upstream.invalid",
            "cert": "x",
            "key": "y",
            "trust": "z",
            "ota_images": [valid, valid],
        }
    )
    with pytest.raises(ValueError):
        route.limits()


def test_offline_staging(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    inert = tmp_path / "example.dat"
    inert.write_bytes(DATA)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "device_firmware",
            "--data",
            str(tmp_path),
            "--sha256",
            DIGEST,
            str(inert),
        ],
    )
    device_firmware.main()
    assert device_firmware.load(tmp_path, DIGEST + ".bin", DIGEST, None) == DATA
    assert len(list((tmp_path / "firmware-v1").iterdir())) == 1
