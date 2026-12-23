"""Synthetic CC3200 mixed-library policies. Two ASGI transports and no sockets."""

import json
import os
import ssl
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI, Request, Response
from grizzlycloud import device_cloud
from grizzlycloud.device import create_device_app
from grizzlycloud.device_upstream import Upstream
from grizzlycloud.service import Service, TagChange
from grizzlycloud.wire import (
    BoxSettings,
    freshness,
    inventory_items,
    inventory_payload,
    marked_items,
)
from starlette.types import Message, Receive, Scope, Send
from test_device_upstream import _taf
from test_management import bundle, sample, started

FIRST, SECOND = "a" * 64, "b" * 64
ORIGINAL = "15aa33ab450304e0"
OTHER = "99ff88ee770304e0"
SLIX = "15aa33ab450104e0"
SIBLING = "15aa33abffffffff"
LOCAL = "15aa33ab460304e0"
AUTH = {"Authorization": "BD " + "f0" * 32}
ZERO = {"Authorization": "BD " + "0" * 64}
CONTENT = "/v2/content/"
CLAIM = "/v1/claim/"
SYNC = "/v1/freshness-check"


class Origin:
    def __init__(self) -> None:
        self.app = FastAPI()
        self.requests: list[tuple[str, str]] = []
        self.inventory: list[dict[str, int]] = []
        self.audio = _taf()
        self.status = 200
        self.change: Callable[[], Awaitable[None]] | None = None

        @self.app.api_route("/{path:path}", methods=["POST", "GET"])
        async def handler(request: Request) -> Response:
            self.requests.append((request.url.hostname or "", request.url.path))
            if self.change:
                change, self.change = self.change, None
                await change()
            if request.url.path == SYNC:
                assert "authorization" not in request.headers
                self.inventory.append(inventory_items(await request.body()))
                # Include unrequested suggestions to test filtering of the reply.
                titles = {key: 1 for key in (ORIGINAL, OTHER, SLIX, SIBLING, LOCAL)}
                return Response(
                    freshness(inventory_payload(titles), {}, BoxSettings(), frozenset(titles))[0]
                )
            assert request.headers.get("authorization") == AUTH["Authorization"]
            if self.status == 0:
                raise httpx.ConnectError("simulated offline")
            return Response(self.audio if self.status == 200 else b"", status_code=self.status)


@pytest.fixture
def origin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Origin:
    fake = Origin()
    config = tmp_path / "synthetic.toml"
    config.write_text(
        "".join(
            f'''[[route]]
box="Box-{identity[:12]}"
origin="https://{identity[0]}.invalid"
cert="unused"
key="unused"
trust="unused"
content_v2=true
claim=true
freshness=true
all_tags={mode}
ruids=["{ORIGINAL}", "{LOCAL}"{exception}]
'''
            for identity, mode, exception in (
                (FIRST, "true", ""),
                (SECOND, "false", f', "{SIBLING}"'),
            )
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("GRIZZLYCLOUD_UPSTREAM_CONFIG", str(config))

    def context(route: device_cloud._Route, _: Path) -> tuple[ssl.SSLContext, str]:
        return ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT), route.box[4] * 64

    def upstream(
        self: Upstream, source: device_cloud.Source, timeout: float = 2
    ) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=fake.app), trust_env=False)

    monkeypatch.setattr(device_cloud, "_context", context)
    monkeypatch.setattr(Upstream, "client", upstream)
    return fake


def speaker(
    service: Service, identity: str = FIRST, *, alias: str | None = None
) -> httpx.AsyncClient:
    app = create_device_app(service)

    async def authenticated(scope: Scope, receive: Receive, send: Send) -> None:
        scope["state"] = {"box_id": "Box-" + (alias or identity)[:12], "device_key": identity}
        await app(scope, receive, send)

    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=authenticated),
        base_url="https://local.invalid",
        headers=AUTH,
    )


async def test_mixed_local_original_and_high_bit_slix(tmp_path: Path, origin: Origin) -> None:
    async with started(tmp_path) as (service, admin), speaker(service) as box:
        result = await admin.post("/api/media", files={"file": ("own.taf", sample())})
        key = result.json()["id"]
        await service.assign(LOCAL, TagChange(media_id=key, nocloud=True))
        await service.assign(OTHER, TagChange(nocloud=True))
        assert (await box.get(CONTENT + LOCAL)).content == sample()
        for ruid in (SLIX, SIBLING, OTHER):
            assert (await box.get(CONTENT + ruid.upper())).status_code == 404
        for ruid in (SLIX, SIBLING, LOCAL, OTHER):
            assert (await box.get(CLAIM + ruid)).status_code == 204
        assert not origin.requests
        payload = inventory_payload(dict.fromkeys((SLIX, SIBLING, LOCAL, OTHER, ORIGINAL), 1))
        assert marked_items((await box.post(SYNC, content=payload)).content) == {LOCAL, ORIGINAL}
        assert origin.inventory == [{ORIGINAL: 1}]
        assert (await box.get(CONTENT + ORIGINAL.upper())).content == _taf()
        assert (await box.get(CLAIM + ORIGINAL)).status_code == 204
        assert origin.requests == [
            ("a.invalid", path) for path in (SYNC, CONTENT + ORIGINAL, CLAIM + ORIGINAL)
        ]
        # Missing local media is still a binding and never falls through to the origin.
        (tmp_path / "media" / (key + ".taf")).unlink()
        assert (await box.get(CONTENT + LOCAL)).status_code == 404
        assert marked_items((await box.post(SYNC, content=payload)).content) == {ORIGINAL}
        assert origin.inventory[-1] == {ORIGINAL: 1}
        assert len(origin.requests) == 4


async def test_zero_on_local_hit_survives_restart_and_is_scoped(
    tmp_path: Path, origin: Origin
) -> None:
    async with started(tmp_path) as (service, admin), speaker(service) as box:
        key = (await admin.post("/api/media", files={"file": ("own.taf", sample())})).json()["id"]
        await service.assign(LOCAL, TagChange(media_id=key, nocloud=True))
        assert (await box.get(CONTENT + LOCAL, headers=ZERO)).content == sample()
        await service.assign(LOCAL, TagChange(media_id=None, nocloud=False))
        assert (await box.get(CLAIM + ORIGINAL, headers=ZERO)).status_code == 204
        assert not origin.requests
    payload = inventory_payload({LOCAL: 2, ORIGINAL: 3, OTHER: 4, SLIX: 5})
    async with started(tmp_path) as (service, _):
        async with speaker(service) as box:
            for ruid in (LOCAL, ORIGINAL):
                assert (await box.get(CONTENT + ruid)).status_code == 404
                assert (await box.get(CLAIM + ruid)).status_code == 204
            assert not origin.requests
            assert marked_items((await box.post(SYNC, content=payload)).content) == {OTHER}
            assert origin.inventory[-1] == {OTHER: 4}
        async with speaker(service, FIRST, alias=SECOND) as mismatch:
            assert (await mismatch.get(CONTENT + ORIGINAL, headers=ZERO)).status_code == 404
        async with speaker(service, SECOND) as other:
            assert (await other.get(CONTENT + OTHER)).status_code == 404
            assert (await other.get(CONTENT + ORIGINAL)).content == _taf()
            assert (await other.get(CONTENT + LOCAL)).content == _taf()
            assert marked_items((await other.post(SYNC, content=payload)).content) == {
                LOCAL,
                ORIGINAL,
            }
            assert origin.inventory[-1] == {LOCAL: 2, ORIGINAL: 3}
        assert all(host == "b.invalid" for host, _ in origin.requests[1:])
    data = (tmp_path / "library.sqlite3").read_bytes()
    assert ZERO["Authorization"].encode() not in data and AUTH["Authorization"].encode() not in data


@pytest.mark.parametrize("denied", [401, 403, 404, 410])
async def test_cache_fallback_is_bounded_and_isolated(
    tmp_path: Path, origin: Origin, denied: int
) -> None:
    path = CONTENT + ORIGINAL
    async with started(tmp_path) as (service, _):
        async with speaker(service) as first:
            assert (await first.get(path)).content == _taf()
            assert (await first.get(path)).content == _taf()
            assert origin.requests == [("a.invalid", path)]
            await first.post(SYNC, content=inventory_payload({ORIGINAL: 1}))
            for code in (0, 503):
                origin.status = code
                assert (await first.get(path)).content == _taf()
            origin.status = denied
            assert (await first.get(path)).status_code == (404 if denied in {404, 410} else 502)
            origin.status = 0
            assert (await first.get(path)).status_code == 502
            origin.status = 200
            assert (await first.get(path)).content == _taf()
        origin.status = 0
        async with speaker(service, SECOND) as second:
            assert (await second.get(path)).status_code == 502
            assert origin.requests[-1] == ("b.invalid", path)
        async with speaker(service) as first:
            assert (await first.get(path)).content == _taf()
            (entry,) = (tmp_path / "upstream-cache").glob("*.taf")
            expired = time.time() - 86401
            os.utime(entry, (expired, expired))
            assert (await first.get(path)).status_code == 502


async def test_policy_change_while_waiting_discards_remote_result(
    tmp_path: Path, origin: Origin
) -> None:
    async with started(tmp_path) as (service, _), speaker(service) as box:

        async def restrict() -> None:
            await service.assign(ORIGINAL, TagChange(nocloud=True))

        payload = inventory_payload({ORIGINAL: 1})
        origin.change = restrict
        assert not marked_items((await box.post(SYNC, content=payload)).content)
        await service.assign(ORIGINAL, TagChange(nocloud=False))
        origin.change = restrict
        assert (await box.get(CONTENT + ORIGINAL)).status_code == 404
        assert not list((tmp_path / "upstream-cache").glob("*.taf"))
        await service.assign(ORIGINAL, TagChange(nocloud=False))
        assert (await box.get(CONTENT + ORIGINAL)).content == _taf()
        await box.post(SYNC, content=payload)
        origin.change = restrict
        origin.status = 503
        assert (await box.get(CONTENT + ORIGINAL)).status_code == 404


async def test_explicit_exception_respects_local_policy(tmp_path: Path, origin: Origin) -> None:
    async with started(tmp_path) as (service, _), speaker(service, SECOND) as box:
        payload = inventory_payload({SIBLING: 4, SLIX: 5, OTHER: 6})
        assert marked_items((await box.post(SYNC, content=payload)).content) == {SIBLING}
        assert origin.inventory[-1] == {SIBLING: 4}
        assert (await box.get(CONTENT + SIBLING)).content == _taf()
        await service.assign(SIBLING, TagChange(nocloud=True))
        assert (await box.get(CONTENT + SIBLING)).status_code == 404
        assert (await box.get(CLAIM + SIBLING)).status_code == 204
        assert not marked_items((await box.post(SYNC, content=payload)).content)
        assert origin.inventory[-1] == {}
        assert origin.requests == [("b.invalid", path) for path in (SYNC, CONTENT + SIBLING, SYNC)]


async def test_cache_delivery_rechecks_after_handoff(
    tmp_path: Path, origin: Origin, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with started(tmp_path) as (service, _), speaker(service) as box:
        assert (await box.get(CONTENT + ORIGINAL)).content == _taf()
        record = service.record

        async def disable(kind: str, **fields: str | None) -> None:
            await record(kind, **fields)
            if kind == "content.requested":
                await service.assign(ORIGINAL, TagChange(nocloud=True))

        monkeypatch.setattr(service, "record", disable)
        assert (await box.get(CONTENT + ORIGINAL)).status_code == 404
        assert len(origin.requests) == 1


@pytest.mark.parametrize("flex", [False, True])
async def test_confirm_original_override_and_keep_private_after_unlink(
    tmp_path: Path, origin: Origin, flex: bool
) -> None:
    path = "/api/tags/" + ORIGINAL
    url = "/api/quick-assignment/flex" if flex else "/api/tags/" + ORIGINAL.upper()
    payload = inventory_payload({ORIGINAL: 7})
    async with started(tmp_path) as (service, admin), speaker(service) as box:
        assert (await box.get(CONTENT + ORIGINAL)).content == origin.audio
        (tag,) = (await service.state()).tags
        assert tag.original_available and tag.source == "original"
        origin.requests.clear()
        key = (await admin.post("/api/media", files={"file": ("own.taf", sample())})).json()["id"]
        body = {"media_id": key}
        if flex:
            body["ruid"] = ORIGINAL
        for rejected in (body, {**body, "nocloud": False}):
            assert (await admin.put(url, json=rejected)).status_code == 422
            assert (await service.state()).tags[0] == tag
            assert (await admin.get("/api/quick-assignment")).json()["flex"] is None
        assert (await admin.put(url, json={**body, "nocloud": True})).status_code == 200
        assert (await admin.put(path, json={"nocloud": False})).status_code == 422
        (local,) = (await service.state()).tags
        assert local.media_id == key and local.source == "local" and local.nocloud
        assert (await box.get(CONTENT + ORIGINAL)).content == sample()
        assert (await box.get(CLAIM + ORIGINAL)).status_code == 204
        assert marked_items((await box.post(SYNC, content=payload)).content) == {ORIGINAL}
        assert origin.inventory == [{}]
        assert origin.requests == [("a.invalid", SYNC)]
        unlinked = (await admin.put(path, json={"media_id": None})).json()
        assert unlinked["nocloud"] and unlinked["source"] == "unassigned"
    async with started(tmp_path) as (service, admin), speaker(service) as box:
        # Even the previously validated cloud cache cannot override a retained block.
        assert (await box.get(CONTENT + ORIGINAL)).status_code == 404
        assert (await box.get(CLAIM + ORIGINAL)).status_code == 204
        assert not marked_items((await box.post(SYNC, content=payload)).content)
        assert origin.inventory == [{}, {}]
        assert origin.requests == [("a.invalid", SYNC)] * 2
        restored = (await admin.put(path, json={"nocloud": False})).json()
        assert restored["source"] == "original"
        assert (await box.get(CONTENT + ORIGINAL)).content == origin.audio


async def test_next_assignment_keeps_original_and_skips_private_aliases_in_source_info(
    tmp_path: Path, origin: Origin
) -> None:
    async with started(tmp_path) as (service, admin), speaker(service) as box:
        key = (await admin.post("/api/media", files={"file": ("own.taf", sample())})).json()["id"]
        assert (await admin.put("/api/quick-assignment/next", json={"media_id": key})).is_success
        assert (await box.get(CONTENT + ORIGINAL)).content == origin.audio
        assert (await admin.get("/api/quick-assignment")).json()["next_media"] == key
        assert (await box.get(CONTENT + SLIX)).content == sample()
        assert not (await admin.get("/api/quick-assignment")).json()["next_media"]
        assert not service.boxes.original_available(SLIX)
        assert not service.boxes.original_available(SIBLING)
        assert service.boxes.original_available(OTHER)
        assert (await box.get(CONTENT + OTHER, headers=ZERO)).status_code == 404
        assert not service.boxes.original_available(OTHER)
        assert origin.requests == [("a.invalid", CONTENT + ORIGINAL)]


async def test_imported_local_original_retains_block_on_unlink(tmp_path: Path) -> None:
    legacy = bundle(
        {
            "library/story.taf": sample(),
            f"content/{ORIGINAL[:8]}/{ORIGINAL[8:]}.json": (
                b'{"source":"lib://story.taf","nocloud":false}'
            ),
        }
    )
    async with started(tmp_path) as (service, admin):
        reply = await admin.post(
            "/api/import/teddycloud?preview=false", files={"file": ("test.zip", legacy)}
        )
        assert reply.status_code == 200
        (tag,) = (await service.state()).tags
        assert tag.media_id and tag.nocloud and tag.source == "local"
        assert (await service.assign(ORIGINAL, TagChange(media_id=None))).nocloud


async def test_original_source_follows_speaker_configuration(
    tmp_path: Path, origin: Origin
) -> None:
    async with started(tmp_path) as (service, admin), speaker(service) as box:
        assert (await box.get(CONTENT + OTHER)).content == origin.audio
        profile = "/api/boxes/Box-" + FIRST[:12]
        # The second source has an explicit allowlist which does not include OTHER.
        for change, expected in (
            ({"enabled": False}, False),
            ({"enabled": True}, True),
            ({"cloud": {"enabled": False}}, False),
            ({"cloud": {"enabled": True, "all_tags": False}}, False),
            ({"cloud": {"all_tags": True}}, True),
        ):
            assert (await admin.patch(profile, json=change)).is_success
            (tag,) = (await admin.get("/api/state")).json()["tags"]
            assert tag["original_available"] is expected
            assert tag["source"] == ("original" if expected else "unassigned")


@pytest.mark.parametrize("prefix", ["by/audioID", "audioID"])
async def test_import_keeps_verified_original_cache_as_library_audio_only(
    tmp_path: Path, origin: Origin, prefix: str
) -> None:
    paths = [f"{prefix}/2345.taf", f"{prefix}/2346.taf", "custom/2345.taf"]
    entries = {"library/" + path: sample() for path in paths}
    rows = [
        {"source": "lib://" + paths[0], "claimed": True, "nocloud": False},
        {"source": "lib://" + paths[0], "claimed": True, "nocloud": True},
        {"source": "lib://" + paths[0], "claimed": False, "nocloud": False},
        {"source": "lib://" + paths[0], "claimed": True},
        {"source": "lib://" + paths[1], "claimed": True, "nocloud": False},
        {"source": "lib://" + paths[2], "claimed": True, "nocloud": False},
    ]
    for n, row in enumerate(rows):
        entries[f"content/{n:08x}/010304e0.json"] = json.dumps(row).encode()
    async with started(tmp_path) as (service, admin), speaker(service):
        reply = await admin.post(
            "/api/import/teddycloud?preview=false",
            files={"file": ("test.zip", bundle(entries))},
        )
        assert reply.status_code == 200 and reply.json()["media"] == 1
        state = await service.state()
        (audio,) = state.media
        original, *local = state.tags
        assert original.source == "original" and not original.nocloud and not original.media_id
        assert len(local) == 5 and all(t.media_id == audio.id and t.nocloud for t in local)


@pytest.fixture
def progressive(origin: Origin) -> Origin:
    path = Path(os.environ["GRIZZLYCLOUD_UPSTREAM_CONFIG"])
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            "content_v2=true", "content_v2=true\nprogressive_cache=true"
        ),
        encoding="utf-8",
    )
    return origin


async def test_progressive_play_and_resume_from_cache(tmp_path: Path, progressive: Origin) -> None:
    async with started(tmp_path) as (service, _), speaker(service) as box:
        audio = progressive.audio
        response = await box.get(CONTENT + ORIGINAL)
        assert response.status_code == 200 and response.content == audio
        directory = tmp_path / "upstream-cache"
        assert [p.read_bytes() for p in directory.glob("*.taf")] == [audio]
        assert not list(directory.glob("*.part"))
        progressive.status = 0
        resume = await box.get(CONTENT + ORIGINAL, headers={"Range": "bytes=4096-"})
        assert resume.status_code == 206 and resume.content == audio[4096:]
        assert len(progressive.requests) == 1


@pytest.mark.parametrize("interrupt", [True, False])
async def test_progressive_incomplete_releases_and_can_retry(
    tmp_path: Path, progressive: Origin, interrupt: bool
) -> None:
    if not interrupt:
        progressive.audio = progressive.audio[:-1] + bytes([progressive.audio[-1] ^ 1])
    async with started(tmp_path) as (service, _):
        upstream = Upstream.from_env(service)
        box = "Box-" + FIRST[:12]
        request = Request(
            {
                "type": "http",
                "method": "GET",
                "path": CONTENT + ORIGINAL,
                "headers": [(b"authorization", AUTH["Authorization"].encode("ascii"))],
                "state": {"box_id": box, "device_key": FIRST},
            }
        )
        entry = await upstream.resolve(service, request, ORIGINAL, 2)
        assert isinstance(entry, device_cloud.Relay)
        access = upstream.entries[(box, ORIGINAL, 2)]
        bodies: list[bytes] = []

        async def send(message: Message) -> None:
            if message["type"] == "http.response.body":
                chunk = message["body"]
                assert isinstance(chunk, bytes)
                bodies.append(chunk)
                if len(bodies) == 1:
                    assert access.lock.locked() and not access.cache.exists()
                    if interrupt:
                        raise ConnectionAbortedError

        async def receive() -> Message:
            raise AssertionError("Unexpected receive")

        from starlette.requests import ClientDisconnect

        with pytest.raises(ClientDisconnect if interrupt else device_cloud.UpstreamError):
            await entry({"type": "http", "asgi": {"spec_version": "2.4"}}, receive, send)
        assert bodies[0] == progressive.audio[:4096] and len(b"".join(bodies)) < len(
            progressive.audio
        )
        assert not access.lock.locked() and not access.cache.exists()
        assert not list(access.cache.parent.glob("*.part"))
        progressive.audio = _taf()
        retry = await upstream.resolve(service, request, ORIGINAL, 2)
        assert isinstance(retry, device_cloud.Relay)
        await retry({"type": "http", "asgi": {"spec_version": "2.4"}}, receive, send)
        assert access.cache.read_bytes() == progressive.audio
        assert not access.lock.locked()
