"""Profile persistence, live-state isolation and listener authorization."""

import asyncio
import ssl
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from grizzlycloud.api import create_app
from grizzlycloud.boxes import ProfileChange
from grizzlycloud.device import create_device_app, record_rtnl
from grizzlycloud.service import Service
from grizzlycloud.tls import listen, server_context
from grizzlycloud.wire import BoxSettings
from httpx import ASGITransport, AsyncClient
from starlette.types import Receive, Scope, Send
from test_integration import HOST, _identity

TAG = bytes.fromhex("12 1c 09 0100000000000000 10 01 18 00 20 0f 28 b343 32 08 ab123456deadbeef")
RUID = "563412abefbeadde"


def action(code: int) -> bytes:
    return bytes.fromhex("1a 07 0d 01000000 10") + bytes([code])


@pytest.fixture
async def service(tmp_path: Path) -> AsyncIterator[Service]:
    service = Service(tmp_path)
    await service.start()
    try:
        yield service
    finally:
        await service.close()


@pytest.fixture
async def admin(service: Service) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(
        transport=ASGITransport(app=create_app(service)), base_url="http://test"
    ) as api:
        yield api


def client(service: Service, box: str | None, defaults: BoxSettings) -> AsyncClient:
    app = create_device_app(service, defaults)

    async def authenticated(scope: Scope, receive: Receive, send: Send) -> None:
        if box:
            scope["state"] = {"box_id": box}
        await app(scope, receive, send)

    return AsyncClient(transport=ASGITransport(app=authenticated), base_url="https://test")


async def test_profile_changes_apply_to_one_box(service: Service, admin: AsyncClient) -> None:
    assert (await admin.get("/api/boxes")).json() == []
    assert (await admin.patch("/api/boxes/new", json={"name": "New"})).status_code == 404
    defaults = BoxSettings(speaker=1)
    async with client(service, "a", defaults) as a, client(service, "b", defaults) as b:
        await a.get("/v1/time")
        await b.get("/v1/time")
        before = (await admin.get("/api/boxes")).json()
        seen = next(row["last_seen"] for row in before if row["id"] == "a")
        change = {
            "name": " Music ",
            "speaker": 2,
            "headphones": 1,
            "skip": False,
            "reverse": True,
            "led": 2,
        }
        saved = (await admin.patch("/api/boxes/a", json=change)).json()
        assert saved["name"] == "Music" and saved["last_seen"] == seen
        assert (await a.post("/v1/freshness-check")).content == bytes.fromhex(
            "1007180220002801300138014002"
        )
        assert (await b.post("/v1/freshness-check")).content == bytes.fromhex(
            "1007180120012800300138004000"
        )
        assert (await a.get("/api/boxes")).status_code == 404
        for bad in [
            {"name": "a" * 81},
            {"enabled": None},
            {"enabled": "true"},
            {"led": 3},
            {"unknown": 1},
            {"speaker": True},
        ]:
            assert (await admin.patch("/api/boxes/a", json=bad)).status_code == 422


async def test_disabled_profile_survives_restart(
    tmp_path: Path, service: Service, admin: AsyncClient
) -> None:
    await record_rtnl(service, "test", TAG)
    async with client(service, "test", BoxSettings()) as speaker:
        first, second = await asyncio.gather(
            admin.patch("/api/boxes/test", json={"enabled": False}),
            admin.patch("/api/boxes/test", json={"name": "Hall"}),
        )
        assert first.status_code == second.status_code == 200
        assert (await speaker.get("/v1/time")).status_code == 403
        assert (await speaker.post("/v1/freshness-check")).status_code == 403
        await record_rtnl(service, "test", action(12))
        assert not any(event.kind == "playback.started" for event in (await service.state()).events)
    async with client(service, None, BoxSettings()) as unknown:
        assert (await unknown.get("/v1/time")).status_code == 403
    await service.close()
    restarted = Service(tmp_path)
    await restarted.start()
    try:
        async with client(restarted, "test", BoxSettings()) as speaker:
            assert (await speaker.get("/v1/time")).status_code == 403
            (profile,) = await restarted.boxes.list(restarted)
            assert profile.name == "Hall" and not profile.online and not profile.enabled
    finally:
        await restarted.close()


async def test_playback_tracks_telemetry_only(service: Service, admin: AsyncClient) -> None:
    await record_rtnl(service, "a", TAG)
    await record_rtnl(service, "a", action(11))
    await record_rtnl(service, "b", action(8))
    await record_rtnl(service, "a", action(12))
    await record_rtnl(service, "a", action(7))
    rows = {row["id"]: row for row in (await admin.get("/api/boxes")).json()}
    assert rows["a"]["charging"] and rows["a"]["ruid"] == RUID
    assert rows["a"]["playback"] == "playing"
    assert not rows["b"]["charging"] and rows["b"]["ruid"] is None
    assert rows["b"]["playback"] == "unknown"
    await record_rtnl(service, "a", action(13))
    await record_rtnl(service, "a", TAG.replace(bytes.fromhex("b343"), bytes.fromhex("b643")))
    removed = next(row for row in (await admin.get("/api/boxes")).json() if row["id"] == "a")
    assert removed["playback"] == "idle" and removed["ruid"] is None
    events = [
        event for event in (await service.state()).events if event.kind.startswith("playback.")
    ]
    assert len(events) == 3 and all(event.ruid == RUID for event in events)


async def test_live_mtls_diagnostics_and_revocation(
    tmp_path: Path, service: Service, admin: AsyncClient
) -> None:
    cert, key = _identity(tmp_path, "server")
    device, device_key = _identity(tmp_path, "speaker")
    context = server_context(cert, key, device)
    tls = ssl.create_default_context(cafile=str(cert))
    tls.load_cert_chain(device, device_key)
    async with listen(service, context, HOST, 0) as listener:
        port = listener.sockets[0].getsockname()[1]  # type: ignore[attr-defined]
        reader, writer = await asyncio.open_connection(HOST, port, ssl=tls)
        try:
            async with service.subscribe() as queue:
                writer.write(len(TAG).to_bytes(4, "big") + TAG)
                await writer.drain()
                while (event := await asyncio.wait_for(queue.get(), 2)).kind != "tag.valid":
                    pass
            info = (await admin.get("/api/device/diagnostics")).json()
            assert info["port"] == port and info["listening"] and info["client_auth_required"]
            assert info["authenticated"] == info["connections"] == info["rtnl_frames"] == 1
            assert (
                info["last_cipher"] and info["last_tls_version"] and info["certificate_expires_at"]
            )
            assert "speaker" not in str(info)
            result = await admin.patch("/api/boxes/" + str(event.box), json={"enabled": False})
            assert result.status_code == 200
            try:
                assert await asyncio.wait_for(reader.read(1), 2) == b""
            except ConnectionError:
                pass
        finally:
            writer.close()
    assert not (await admin.get("/api/device/diagnostics")).json()["listening"]


async def test_boot_clears_live_state_while_heartbeat_preserves_it(
    service: Service, admin: AsyncClient
) -> None:
    await record_rtnl(service, "test", TAG)
    await record_rtnl(service, "test", action(12))
    service.boxes._heartbeats.clear()
    await record_rtnl(service, "test", action(127))
    await record_rtnl(service, "test", action(127))
    assert [event.kind for event in (await service.state()).events].count("box.heartbeat") == 1
    assert (await admin.get("/api/boxes")).json()[0]["playback"] == "playing"
    async with client(service, "test", BoxSettings()) as speaker:
        assert (await speaker.get("/v1/time")).status_code == 200
    reset = (await admin.get("/api/boxes")).json()[0]
    assert reset["playback"] == "unknown" and not reset["ruid"]


async def test_offline_docs_and_reset_preserves_access(
    service: Service, admin: AsyncClient
) -> None:
    page = await admin.get("/docs")
    assert page.status_code == 200 and "/swagger/swagger-ui-bundle.js" in page.text
    assert "https://" not in page.text and "http://" not in page.text
    await service.record("box.seen", box="private")
    await admin.patch("/api/boxes/private", json={"speaker": 3, "name": "Custom", "enabled": False})
    item = (await admin.delete("/api/boxes/private/overrides")).json()
    assert (
        item["speaker"] == service.boxes.defaults.speaker
        and not item["enabled"]
        and not item["name"]
    )
    assert (await admin.delete("/api/boxes/unknown/overrides")).status_code == 404
    assert not service.boxes.allowed("private")


async def test_last_completed_reply_survives_restart(tmp_path: Path) -> None:
    service = Service(tmp_path)
    await service.start()
    try:
        async with client(service, "a", BoxSettings()) as speaker:
            await speaker.get("/v1/time")
            await speaker.post("/v1/freshness-check")
            await service.boxes.update(service, "a", ProfileChange(speaker=2, reverse=True))
            assert (await speaker.post("/v1/freshness-check")).status_code == 200
            sent = (await service.boxes.list(service))[0].sync.model_copy()
            assert not sent.pending and sent.sent_at and sent.source == "local"
            assert sent.values and sent.values.speaker == 2 and sent.values.reverse
            await service.boxes.update(service, "a", ProfileChange(speaker=1))
            assert (await speaker.post("/v1/freshness-check", content=b"\x80")).status_code == 400
            prepared = service.boxes.prepare_sync("a", None)
            # Preparing a response without sending it must leave the last receipt intact.
            service.boxes.sync_response("a", prepared, b"")
        async with client(service, "b", BoxSettings()) as other:
            await other.get("/v1/time")
    finally:
        await service.close()

    restarted = Service(tmp_path)
    await restarted.start()
    try:
        profiles = {item.id: item for item in await restarted.boxes.list(restarted)}
        assert profiles["a"].speaker == 1
        assert profiles["a"].sync == sent.model_copy(update={"pending": True})
        assert profiles["b"].sync.sent_at is None
        async with client(restarted, "a", BoxSettings()) as speaker:
            assert (await speaker.post("/v1/freshness-check")).status_code == 200
        current = next(
            item.sync for item in await restarted.boxes.list(restarted) if item.id == "a"
        )
        assert not current.pending and current.values and current.values.speaker == 1
    finally:
        await restarted.close()


async def test_seven_settings_on_poll(service: Service, admin: AsyncClient) -> None:
    from grizzlycloud.wire import settings_from_reply

    url = "/api/boxes/a"
    async with client(service, "a", BoxSettings()) as speaker:
        assert (await admin.post(url + "/sync")).status_code == 404
        await speaker.get("/v1/time")
        dto = {
            "speaker": 2,
            "headphones": 1,
            "skip": False,
            "reverse": True,
            "led": 2,
            "override_fields": True,
            "field2": 129,
            "field6": 3,
        }
        pending = (await admin.patch(url, json=dto)).json()["sync"]
        assert pending == {"pending": True, "sent_at": None, "source": None, "values": None}
        assert (await speaker.post("/v1/freshness-check", content=b"\x80")).status_code == 400
        assert (await admin.get("/api/boxes")).json()[0]["sync"]["pending"]
        raw = (await speaker.post("/v1/freshness-check")).content
        assert raw == bytes.fromhex("108101180220002801300338014002")
        posted = (await admin.get("/api/boxes")).json()[0]["sync"]
        assert posted["sent_at"] and posted["source"] == "local" and not posted["pending"]
        assert BoxSettings(**posted["values"]) == settings_from_reply(raw)
        assert not (await admin.patch(url, json={"name": "Test"})).json()["sync"]["pending"]
        assert (await admin.post(url + "/sync")).json()["sync"]["pending"]
        await admin.patch(url, json={"override_fields": False, "override_cloud": False})
        raw = (await speaker.post("/v1/freshness-check")).content
        assert raw == bytes.fromhex("1007180220002801300138014002")
        assert (await admin.get("/api/boxes")).json()[0]["sync"]["source"] == "fallback"
        for bad in (
            {"field6": -1},
            {"field2": 2**32},
            {"field6": True},
            {"cloud": {"bad": True}},
            {"cloud": {"time": True}},
        ):
            assert (await admin.patch(url, json=bad)).status_code == 422


async def test_cloud_precedence_and_concurrent_edit(service: Service, admin: AsyncClient) -> None:
    from grizzlycloud.wire import freshness, settings_from_reply

    store = service.boxes
    await service.record("box.seen", box="a")
    store.cloud_limits["a"] = dict.fromkeys(
        ["enabled", "freshness", "log", "time", "cloud_reset", "ota_delivery"], True
    )
    store.cloud_defaults["a"] = {"enabled": True, "freshness": True}
    url = "/api/boxes/a"
    upstream = bytes.fromhex("1009180220002801300538014002")
    local = store.prepare_sync("a", upstream)
    assert local.source == "local" and local.values.speaker == 0
    await admin.patch(url, json={"override_cloud": False, "override_fields": True, "field2": 31})
    assert store.prepare_sync("a", b"bad").source == "fallback"
    assert (
        store.prepare_sync("a", bytes.fromhex("1009180620002801300538014002")).source == "fallback"
    )
    snapshot = store.prepare_sync("a", upstream)
    assert snapshot.source == "cloud" and snapshot.values == settings_from_reply(upstream)
    data, _ = freshness(b"", {}, snapshot.values)
    assert data == upstream
    await admin.patch(url, json={"speaker": 1, "cloud": {"time": True}})
    response = store.sync_response("a", snapshot, data)
    assert response.background
    await response.background()
    status = (await admin.get("/api/boxes")).json()[0]
    assert status["sync"]["pending"] and status["sync"]["source"] == "cloud"
    assert status["sync"]["values"]["speaker"] == 2
    assert status["speaker"] == 1
    await admin.patch(url, json={"cloud": {"log": True, "ota_delivery": True, "cloud_reset": True}})
    assert store.cloud_policy("a")["time"] and store.cloud_policy("a")["log"]
    assert not store.cloud_policy("other")["time"]
    await admin.patch(url, json={"cloud": {"enabled": False}})
    assert not any(store.cloud_policy("a").values())
    assert store.prepare_sync("a", upstream).source == "fallback"
    await admin.patch(url, json={"cloud": {"enabled": True}})
    assert store.cloud_policy("a")["log"]
    assert (
        not store.cloud_policy("a")["ota_delivery"] and not store.cloud_policy("a")["cloud_reset"]
    )
    await admin.delete(url + "/overrides")
    assert store.cloud_policy("a")["time"] and store.settings("a") == BoxSettings()


def test_expert_fields_and_305_byte_envelope() -> None:
    from grizzlycloud.wire import freshness, inventory_payload, settings_from_reply

    tags = {f"{i:016x}": i for i in range(60)}
    settings = BoxSettings(field2=2**32 - 1, field6=2**31)
    response, count = freshness(inventory_payload(tags), dict.fromkeys(tags, 789), settings)
    assert len(response) <= 305 and count == 30
    assert settings_from_reply(response) == settings
    assert response.endswith(
        bytes.fromhex("10ffffffffffffffffff011800200128003080808080f8ffffffff0138004000")
    )


async def test_provisioned_profile_uses_real_identity_but_never_fakes_activity(
    tmp_path: Path, service: Service, admin: AsyncClient
) -> None:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes

    public, _ = _identity(tmp_path, "preflight")
    key = await service.boxes.provision(
        service, public, "Reading room", BoxSettings(speaker=2, headphones=1, reverse=True)
    )
    assert (
        key
        == "Box-"
        + x509.load_pem_x509_certificate(public.read_bytes())
        .fingerprint(hashes.SHA256())
        .hex()[:12]
    )
    assert not (await service.state()).boxes
    item = (await admin.get("/api/boxes")).json()[0]
    assert item["last_seen"] is None and not item["online"] and item["sync"]["pending"]
    assert item["speaker"] == 2 and item["headphones"] == 1 and item["reverse"]
    await admin.patch("/api/boxes/" + key, json={"speaker": 1})
    await service.boxes.provision(service, public, "Updated", BoxSettings())
    await service.close()
    await service.start()
    assert len(await service.boxes.list(service)) == 1 and service.boxes.settings(key).speaker == 1
    async with client(service, key, BoxSettings()) as speaker:
        await speaker.get("/v1/time")
        raw = await speaker.post("/v1/freshness-check")
        assert raw.content == bytes.fromhex("1007180120012801300138014000")
    profiles = (await admin.get("/api/boxes")).json()
    assert len(profiles) == 1 and profiles[0]["online"] and profiles[0]["last_seen"]
    assert not profiles[0]["sync"]["pending"]
