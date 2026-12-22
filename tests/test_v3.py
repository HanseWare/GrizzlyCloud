"""Exercise V3 HTTP independently of the physical listener or external services."""

import hashlib
import json
import ssl
from pathlib import Path

import httpx
import pytest
from grizzlycloud.device import create_device_app
from grizzlycloud.device_cloud import Cloud, Source
from grizzlycloud.device_upstream import Upstream
from grizzlycloud.figures_store import set_model
from grizzlycloud.taf import build_header
from grizzlycloud.wire import BoxSettings
from starlette.types import Receive, Scope, Send
from test_box_profiles import client
from test_management import RUID, TAG, sample, setup, started

META = "/v3/content-meta/"
CH = "/v3/chapter/"
SYNC = "/v3/freshness-check"
OTHER = "01234567890304e0"


async def test_local(tmp_path: Path) -> None:
    async with started(tmp_path) as (service, admin):
        key = await setup(admin)
        async with client(service, None, BoxSettings()) as guest:
            assert (await guest.get(META + RUID)).status_code == 403
        async with client(service, "one", BoxSettings()) as box:
            check = {"content": {RUID: 2345, OTHER: 0}}
            assert (await box.post(SYNC, json=check)).json() == {"items": []}
            assert (await box.post(SYNC, json={"content": {RUID: 0}})).json() == {
                "items": [RUID.upper()]
            }
            for raw in [
                b"{}",
                b"[1]",
                b'{"content":{"a":1}}',
                json.dumps({"content": {RUID: -1}}).encode(),
                json.dumps({"content": {RUID: True}}).encode(),
                json.dumps({"content": {RUID: 1, RUID.upper(): 1}}).encode(),
            ]:
                assert (await box.post(SYNC, content=raw)).status_code == 400
            assert (await box.post(SYNC, content=bytes(131073))).status_code == 413
            await admin.put(TAG, json={"name": "Test", "media_id": key, "live": True})
            assert (await box.post(SYNC, json=check)).json() == {"items": [RUID.upper()]}
            async with service._sessions.begin() as session:
                await set_model(session, RUID, "Model-42")
            meta = (await box.get(META + RUID.upper())).json()
            assert meta["tonieSalesId"] == "Model-42"
            assert meta["version"] == 2345 and meta["resumeBehavior"] == "alwaysReset"
            item = meta["content"][0]
            audio = sample()[4096:]
            assert item["fileSize"] == len(audio)
            url = CH + item["name"]
            assert (await box.get(url)).content == audio
            assert (await box.get(CH + "teddycloud_00_" + RUID)).content == audio
            for value, expected in [("0-19", audio[:20]), ("5-", audio[5:]), ("-18", audio[-18:])]:
                result = await box.get(url, headers={"Range": "bytes=" + value})
                assert result.status_code == 206 and result.content == expected
            assert (await box.get(url, headers={"Range": "bytes=12000-"})).status_code == 416
            assert (await box.get(url + "a")).status_code == 404
            assert (await box.post("/v3/check-ota")).json() == {}
            assert (await box.post("/v3/setup-status")).content == b""
            assert (await box.get("/v3/ota/3/abc")).status_code == 404
            await admin.delete(TAG)
            assert (await box.get(url)).status_code == 404


async def test_chapter_boundary(tmp_path: Path) -> None:
    def page(body: bytes) -> bytes:
        n, rest = divmod(len(body), 255)
        return b"OggS" + bytes(22) + bytes([1 + n]) + b"\xff" * n + bytes([rest]) + body

    header = page(b"OpusHead" + bytes(11)) + page(b"OpusTags")
    first = page(bytes(4096 - len(header) - 28 - 15))
    assert len(header + first) == 4096
    last = page(b"Second chapter")
    payload = header + first + last
    taf = (
        build_header(9, len(payload), hashlib.sha1(payload, usedforsecurity=False).digest(), (0, 1))
        + payload
    )
    async with started(tmp_path) as (service, admin):
        upload = await admin.post(
            "/api/media", files={"file": ("a.taf", taf)}, data={"title": "Test"}
        )
        await admin.put(TAG, json={"name": "Example", "media_id": upload.json()["id"]})
        async with client(service, "one", BoxSettings()) as box:
            items = (await box.get(META + RUID)).json()["content"]
            assert [v["fileSize"] for v in items] == [4096, len(header + last)]
            assert (await box.get(CH + items[0]["name"])).content == header + first
            url = CH + items[1]["name"]
            assert (await box.get(url)).content == header + last
            response = await box.get(
                url, headers={"Range": f"bytes={len(header) - 7}-{len(header) + 7}"}
            )
            assert response.content == header[-7:] + last[:8]


async def test_forwarded_scope(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        output: dict[str, object]
        seen.append(req.url.path)
        assert req.headers.get("cookie") is None
        if req.url.path == SYNC:
            assert json.loads(req.content) == {"content": {OTHER.upper(): 4}}
            output = {"items": [OTHER, RUID]}
        elif req.url.path == META + OTHER:
            output = {"content": [{"name": "episode.ogg"}]}
        elif req.url.path in (CH + "episode.ogg", "/v3/ota/2/abc"):
            return httpx.Response(
                200, headers={"content-length": "3"}, stream=httpx.ByteStream(b"abc")
            )
        else:
            output = {"ok": True}
        return httpx.Response(200, stream=httpx.ByteStream(json.dumps(output).encode()))

    async with started(tmp_path) as (service, admin):
        await setup(admin)
        remote = Upstream()
        for box in ["one", "two"]:
            remote.sources[box] = Source(
                "https://upstream.invalid",
                ssl.create_default_context(),
                "",
                {OTHER, RUID},
                100,
                False,
            )
            service.boxes.cloud_limits[box] = dict.fromkeys(
                [
                    "enabled",
                    "v3_meta",
                    "v3_chapter",
                    "v3_setup",
                    "v3_ota",
                    "v3_freshness",
                    "ota_delivery",
                ],
                True,
            )
            service.boxes.cloud_defaults[box] = service.boxes.cloud_limits[box].copy()
        monkeypatch.setattr(Upstream, "from_env", lambda _: remote)
        monkeypatch.setattr(
            Cloud, "client", lambda *_: httpx.AsyncClient(transport=httpx.MockTransport(handler))
        )
        app = create_device_app(service)
        identity = "one"

        async def authenticated(scope: Scope, receive: Receive, send: Send) -> None:
            scope["state"] = {"box_id": identity}
            await app(scope, receive, send)

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=authenticated), base_url="https://test"
        ) as caller:
            sync = await caller.post(SYNC, json={"content": {RUID: 2345, OTHER: 4}})
            assert sync.json() == {"items": [OTHER.upper()]}
            path = CH + "episode.ogg"
            assert (await caller.get(path)).status_code == 404
            assert (await caller.get(META + OTHER)).status_code == 200
            identity = "two"
            assert (await caller.get(path)).status_code == 404
            identity = "one"
            assert (await caller.get(path + "?auth=x")).content == b"abc"
            assert (await caller.post("/v3/setup-status", json={})).json() == {"ok": True}
            assert (await caller.post("/v3/check-ota", json={})).json() == {"ok": True}
            assert (await caller.get("/v3/ota/2/abc")).content == b"abc"
            service.boxes.cloud_limits["one"]["ota_delivery"] = False
            assert (await caller.get("/v3/ota/2/abc")).status_code == 404
            await admin.put("/api/tags/" + OTHER, json={"name": "Local", "nocloud": True})
            assert (await caller.get(path)).status_code == 404
            assert (await caller.get(META + OTHER)).status_code == 404
            assert seen == [
                SYNC,
                META + OTHER,
                path,
                "/v3/setup-status",
                "/v3/check-ota",
                "/v3/ota/2/abc",
            ]
