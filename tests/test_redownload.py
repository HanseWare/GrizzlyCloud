"""Per-speaker redownloads through in-process admin, device and origin applications."""

from pathlib import Path

import httpx
import test_mixed_tags
from grizzlycloud.service import Service, TagChange
from grizzlycloud.wire import inventory_payload, marked_items
from test_management import sample, started
from test_mixed_tags import (
    CONTENT,
    FIRST,
    LOCAL,
    ORIGINAL,
    OTHER,
    SECOND,
    SLIX,
    SYNC,
    ZERO,
    Origin,
    speaker,
)

# Register the isolated ASGI fixture in this module only.
origin = test_mixed_tags.origin

A = "Box-" + FIRST[:12]
B = "Box-" + SECOND[:12]
# Accepted by A's prefix rule, but never suggested by the synthetic origin.
QUIET = "6a8793bc010304e0"
AUDIO = 2345  # test_management.sample()


def path(ruid: str, box: str = "") -> str:
    return f"/api/tags/{ruid}/redownloads" + (f"/{box}" if box else "")


async def seed(service: Service, *tags: str) -> None:
    for box in (A, B):
        await service.record("box.connected", box=box)
    for tag in tags:
        await service.observe(tag)


async def local(admin: httpx.AsyncClient) -> str:
    response = await admin.post("/api/media", files={"file": ("sample.taf", sample())})
    assert response.status_code == 201 and response.json()["audio_id"] == AUDIO
    return str(response.json()["id"])


async def info(admin: httpx.AsyncClient, ruid: str, box: str = A) -> dict[str, object]:
    result = await admin.get(path(ruid))
    assert result.status_code == 200
    rows = result.json()
    assert len(rows) == 2 and {row["box_id"] for row in rows} == {A, B}
    (row,) = [item for item in rows if item["box_id"] == box]
    assert set(row) == {"box_id", "name", "source", "pending", "reason"}
    assert isinstance(row["name"], str)
    return dict(row)


async def change(
    admin: httpx.AsyncClient, ruid: str, *, box: str = A, cancel: bool = False
) -> dict[str, object]:
    result = await admin.request("DELETE" if cancel else "PUT", path(ruid, box))
    assert result.status_code == 200
    state = await info(admin, ruid, box)
    assert result.json() == state and state["pending"] is (not cancel)
    return state


async def sync(box: httpx.AsyncClient, entries: dict[str, int]) -> set[str]:
    response = await box.post(SYNC, content=inventory_payload(entries))
    assert response.status_code == 200 and len(response.content) <= 305
    return marked_items(response.content)


async def test_unknown_targets_and_validation(tmp_path: Path, origin: Origin) -> None:
    async with started(tmp_path) as (service, admin):
        await service.observe(ORIGINAL)
        result = await admin.get(path(ORIGINAL))
        assert result.status_code == 200 and result.json() == []
        for method in ("PUT", "DELETE"):
            assert (await admin.request(method, path(ORIGINAL, A))).status_code == 404
        await seed(service)
        for method in ("GET", "PUT", "DELETE"):
            box = "" if method == "GET" else A
            assert (await admin.request(method, path(OTHER, box))).status_code == 404
            for invalid in ("abcd", "g" * 16, ORIGINAL + "0"):
                assert (await admin.request(method, path(invalid, box))).status_code == 422
        assert not origin.requests


async def test_local_nocloud_is_scoped_and_requires_a_complete_response(
    tmp_path: Path, origin: Origin
) -> None:
    async with (
        started(tmp_path) as (service, admin),
        speaker(service) as first,
        speaker(service, SECOND) as other,
    ):
        await seed(service, LOCAL, SLIX)
        assert (await admin.patch("/api/boxes/" + A, json={"name": "Kitchen"})).status_code == 200
        key = await local(admin)
        for tag in (LOCAL, SLIX):
            await service.assign(tag, TagChange(media_id=key, nocloud=True))
        before = {
            "box_id": A,
            "name": "Kitchen",
            "source": "local",
            "pending": False,
            "reason": None,
        }
        assert await info(admin, LOCAL.upper()) == before
        expected = before | {"pending": True}
        seen = (await service.state()).boxes
        assert await change(admin, LOCAL.upper()) == expected
        assert await change(admin, LOCAL) == expected
        queued = await service.state()
        assert queued.boxes == seen
        assert [(e.box, e.ruid) for e in queued.events if e.kind == "redownload.queued"] == [
            (A, LOCAL)
        ]
        assert not origin.requests
        assert (await info(admin, LOCAL, B))["pending"] is False
        assert await sync(first, {SLIX: AUDIO}) == set()
        inventory = {SLIX: AUDIO, LOCAL: AUDIO}
        assert await sync(other, inventory) == set()
        assert (await other.get(CONTENT + LOCAL)).content == sample()
        assert (await first.get(CONTENT + SLIX)).content == sample()
        assert await sync(first, inventory) == {LOCAL}
        partial = await first.get(
            CONTENT + LOCAL, headers={"Range": "bytes=4096-", "If-Range": str(AUDIO)}
        )
        assert partial.status_code == 206 and partial.content == sample()[4096:]
        assert await info(admin, LOCAL) == expected
        assert await sync(first, inventory) == {LOCAL}
        complete = await first.get(CONTENT + LOCAL)
        assert complete.status_code == 200 and complete.content == sample()
        assert await info(admin, LOCAL) == before
        sent = [e for e in (await service.state()).events if e.kind == "redownload.sent"]
        assert [(e.box, e.ruid) for e in sent] == [(A, LOCAL)]
        assert await sync(first, inventory) == set()
        assert origin.inventory and all(not items for items in origin.inventory)
        assert all(route == SYNC for _, route in origin.requests)


async def test_forced_marks_take_priority_without_overflow(tmp_path: Path, origin: Origin) -> None:
    async with started(tmp_path) as (service, admin), speaker(service) as box:
        await seed(service, LOCAL)
        key = await local(admin)
        ordinary = [f"{index:010x}0104e0" for index in range(35)]
        for tag in [*ordinary, LOCAL]:
            await service.assign(tag, TagChange(media_id=key, nocloud=True))
        await change(admin, LOCAL)
        inventory = dict.fromkeys(ordinary, AUDIO - 1) | {LOCAL: AUDIO}
        response = await box.post(SYNC, content=inventory_payload(inventory))
        assert response.status_code == 200 and len(response.content) <= 305
        # The queued tag occurs last in the input, but first in the repeated stale field.
        assert response.content.startswith(bytes.fromhex("09" + LOCAL))
        assert marked_items(response.content) == {LOCAL, *ordinary[:31]}
        assert (await info(admin, LOCAL))["pending"] is True
        await change(admin, LOCAL, cancel=True)
        assert await sync(box, inventory) == set(ordinary[:32])
        assert all(not items for items in origin.inventory)


async def test_cloud_refresh_survives_restart_and_retries_without_stale_fallback(
    tmp_path: Path, origin: Origin
) -> None:
    url = CONTENT + QUIET
    inventory = {QUIET: 7}
    old = origin.audio
    async with started(tmp_path) as (service, admin), speaker(service) as box:
        await seed(service, QUIET)
        assert (await box.get(url)).content == old
        assert (await box.get(url)).content == old
        assert origin.requests == [("a.invalid", url)]
        assert await sync(box, inventory) == set()
        origin.requests.clear()
        queued = await change(admin, QUIET)
        assert queued["source"] == "cloud" and queued["reason"] is None
        assert not origin.requests
    async with started(tmp_path) as (service, admin), speaker(service) as box:
        assert await info(admin, QUIET) == queued
        assert await sync(box, inventory) == {QUIET}
        assert origin.inventory[-1] == inventory
        for failure in (503, 0):
            origin.status = failure
            failed = await box.get(url)
            assert failed.status_code == 502 and failed.content != old
            assert await info(admin, QUIET) == queued
            assert await sync(box, inventory) == {QUIET}
        origin.status, origin.audio = 200, sample()
        assert origin.audio != old
        assert (await box.get(url)).content == origin.audio
        assert (await info(admin, QUIET))["pending"] is False
        assert await sync(box, {QUIET: AUDIO}) == set()
        assert (await box.get(url)).content == origin.audio
        assert origin.requests.count(("a.invalid", url)) == 3


async def test_cancel_is_idempotent_and_does_not_evict_a_usable_cache(
    tmp_path: Path, origin: Origin
) -> None:
    async with started(tmp_path) as (service, admin), speaker(service) as box:
        await seed(service, QUIET)
        url = CONTENT + QUIET
        assert (await box.get(url)).content == origin.audio
        await change(admin, QUIET)
        canceled = await change(admin, QUIET, cancel=True)
        assert await change(admin, QUIET, cancel=True) == canceled
        origin.status = 503
        assert await sync(box, {QUIET: 7}) == set()
        assert (await box.get(url)).content == origin.audio
        assert origin.requests.count(("a.invalid", url)) == 1


async def test_denials_are_local_and_revoked_requests_can_be_canceled(
    tmp_path: Path, origin: Origin
) -> None:
    async with started(tmp_path) as (service, admin), speaker(service) as box:
        await seed(service, SLIX, OTHER, ORIGINAL, LOCAL, QUIET)
        await service.assign(OTHER, TagChange(nocloud=True))
        missing = await local(admin)
        await service.assign(LOCAL, TagChange(media_id=missing, nocloud=True))
        (tmp_path / "media" / (missing + ".taf")).unlink()
        assert (await box.get(CONTENT + ORIGINAL, headers=ZERO)).status_code == 404
        assert (await info(admin, ORIGINAL, B))["source"] == "cloud"

        async def denied(tag: str, box_id: str, reason: str) -> None:
            row = await info(admin, tag, box_id)
            assert row["source"] is None and row["reason"] == reason
            assert (await admin.put(path(tag, box_id))).status_code == 409
            assert await info(admin, tag, box_id) == row

        await denied(LOCAL, A, "missing")
        await denied(OTHER, A, "private")
        await denied(ORIGINAL, A, "private")
        await denied(SLIX, A, "excluded")
        await denied(QUIET, B, "excluded")
        await change(admin, QUIET)
        off = await admin.patch("/api/boxes/" + A, json={"cloud": {"content_v2": False}})
        assert off.status_code == 200
        assert (await info(admin, QUIET))["pending"] is True
        await denied(QUIET, A, "disabled")
        await change(admin, QUIET, cancel=True)
        assert (await admin.patch("/api/boxes/" + B, json={"enabled": False})).status_code == 200
        await denied(ORIGINAL, B, "blocked")
        assert not origin.requests


async def test_explicit_download_never_enables_upstream_sync(
    tmp_path: Path, origin: Origin
) -> None:
    async with started(tmp_path) as (service, admin), speaker(service) as box:
        await seed(service, QUIET)
        result = await admin.patch("/api/boxes/" + A, json={"cloud": {"freshness": False}})
        assert result.status_code == 200
        await change(admin, QUIET)
        assert await sync(box, {QUIET: 7}) == {QUIET}
        assert not origin.requests
        assert (await box.get(CONTENT + QUIET)).content == origin.audio
        assert await sync(box, {QUIET: 7}) == set()
        assert origin.requests == [("a.invalid", CONTENT + QUIET)]


async def test_queued_cloud_request_cannot_replace_a_new_local_assignment(
    tmp_path: Path, origin: Origin
) -> None:
    async with started(tmp_path) as (service, admin), speaker(service) as box:
        await seed(service, QUIET)
        await change(admin, QUIET)
        await service.assign(QUIET, TagChange(media_id=await local(admin), nocloud=True))
        assert (await info(admin, QUIET))["source"] == "local"
        assert await sync(box, {QUIET: AUDIO}) == set()
        # A normal stale local audio ID must still be refreshed.
        assert await sync(box, {QUIET: AUDIO - 1}) == {QUIET}
        assert (await box.get(CONTENT + QUIET)).content == sample()
        assert all(route == SYNC for _, route in origin.requests)
        assert all(not items for items in origin.inventory)


async def test_unlinking_local_media_does_not_force_an_upstream_download(
    tmp_path: Path, origin: Origin
) -> None:
    async with started(tmp_path) as (service, admin), speaker(service) as box:
        await seed(service, QUIET)
        url = CONTENT + QUIET
        assert (await box.get(url)).content == origin.audio
        await service.assign(QUIET, TagChange(media_id=await local(admin), nocloud=True))
        await change(admin, QUIET)
        await service.assign(QUIET, TagChange(media_id=None, nocloud=False))
        assert (await info(admin, QUIET))["source"] == "cloud"
        assert await sync(box, {QUIET: 7}) == set()
        origin.status = 503
        assert (await box.get(url)).content == origin.audio
        assert origin.requests.count(("a.invalid", url)) == 1


async def test_requeue_during_origin_request_survives_old_response(
    tmp_path: Path, origin: Origin
) -> None:
    async with started(tmp_path) as (service, admin), speaker(service) as box:
        await seed(service, QUIET)
        await change(admin, QUIET)

        async def replace() -> None:
            await change(admin, QUIET, cancel=True)
            await change(admin, QUIET)

        origin.change = replace
        assert (await box.get(CONTENT + QUIET)).content == origin.audio
        assert (await info(admin, QUIET))["pending"] is True
        assert not any(e.kind == "redownload.sent" for e in (await service.state()).events)
        assert (await box.get(CONTENT + QUIET)).content == origin.audio
        assert (await info(admin, QUIET))["pending"] is False
        assert origin.requests == [("a.invalid", CONTENT + QUIET)] * 2


async def test_cloud_ticket_requires_matching_authenticated_speaker(
    tmp_path: Path, origin: Origin
) -> None:
    async with started(tmp_path) as (service, admin):
        await seed(service, QUIET)
        async with speaker(service, SECOND, alias=FIRST) as wrong:
            await change(admin, QUIET)
            assert await sync(wrong, {QUIET: 7}) == set()
            assert (await wrong.get(CONTENT + QUIET)).status_code == 404
            assert (await info(admin, QUIET))["pending"] is True
            assert not origin.requests
        async with speaker(service) as right:
            assert await sync(right, {QUIET: 7}) == {QUIET}
            assert (await right.get(CONTENT + QUIET)).content == origin.audio
            assert (await info(admin, QUIET))["pending"] is False


async def test_removal_and_reassignment_do_not_revive_requests(
    tmp_path: Path, origin: Origin
) -> None:
    async with started(tmp_path) as (service, admin), speaker(service) as box:
        await seed(service, QUIET)
        await change(admin, QUIET)
        await service.assign(QUIET, TagChange(name="Still the same tag"))
        assert (await info(admin, QUIET))["pending"]
        await service.assign(QUIET, TagChange(media_id=await local(admin), nocloud=True))
        await service.assign(QUIET, TagChange(media_id=None, nocloud=False))
        assert not (await info(admin, QUIET))["pending"]
        await change(admin, QUIET)
        assert (await admin.delete("/api/tags/" + QUIET)).status_code == 204
        await service.observe(QUIET)
        assert not (await info(admin, QUIET))["pending"]
        assert not await sync(box, {QUIET: AUDIO})
