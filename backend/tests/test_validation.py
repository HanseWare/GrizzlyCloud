"""Exercise opt-in diagnostics on generated TAF files without changing normal import."""

import hashlib
import io
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from grizzlycloud import taf, validation
from grizzlycloud.api import create_app
from grizzlycloud.service import Service
from httpx import ASGITransport, AsyncClient
from test_media_jobs import _finish, _tone, _upload

CHECK = "/api/library/check"
ALL = CHECK + "?full_taf_validation=true&track_pos_taf_validation=true&tap_taf_validation=true"


@pytest.fixture
async def api(tmp_path: Path) -> AsyncIterator[AsyncClient]:
    service = Service(tmp_path)
    await service.start()
    try:
        async with AsyncClient(
            transport=ASGITransport(app=create_app(service)), base_url="http://localhost"
        ) as client:
            yield client
    finally:
        await service.close()


async def test_validation_scans_repeated_sources_and_missing_references(api: AsyncClient) -> None:
    key = await _upload(api, "Wave.wav", _tone(370))
    job = await api.post("/api/jobs/playlist", json={"title": "Together", "media_ids": [key, key]})
    item = await _finish(api, job.json())
    assert item["status"] == "completed"
    check = (await api.post(ALL)).json()
    assert check["issues"] == []
    assert check["checks"]["pages"] > 6
    assert check["checks"]["sources"] == 2
    assert check["checks"]["positions"] == 3
    assert (await api.delete("/api/media/" + key)).status_code == 204
    assert (await api.post(CHECK)).json()["issues"] == []
    after = (await api.post(ALL)).json()
    assert [(issue["kind"], issue["chapter"]) for issue in after["issues"]] == [
        ("playlist_source_missing", 1),
        ("playlist_source_missing", 2),
    ]
    assert (await api.get("/api/media/" + item["media_id"] + "/audio")).status_code == 200


async def test_strict_checks_distinguish_crc_and_duplicate_chapter(api: AsyncClient) -> None:
    key = await _upload(api, "Note.wav", _tone(612))
    sound = (await api.get(f"/api/media/{key}/download")).content
    payload = sound[taf.BLOCK :]
    with pytest.raises(validation.InvalidPayload):
        validation.full_payload(io.BytesIO(payload), len(payload), bytes(20))
    with pytest.raises(validation.InvalidPage):
        validation.full_payload(io.BytesIO(payload[:-1]), len(payload), bytes(20))

    # A valid outer TAF checksum does not guarantee an intact inner Ogg checksum.
    damaged = bytearray(payload)
    damaged[-1] ^= 1
    checksum = hashlib.sha1(damaged, usedforsecurity=False).digest()
    crc = taf.build_header(478, len(payload), checksum) + damaged
    duplicate = (
        taf.build_header(479, len(payload), taf._parse_header(sound[: taf.BLOCK]).digest, (0, 0))
        + payload
    )
    for data in (crc, duplicate):
        result = await api.post("/api/media", files={"file": ("sample.taf", data)})
        assert result.status_code == 201
    assert (await api.post(CHECK)).json()["issues"] == []
    full = (await api.post(CHECK + "?full_taf_validation=true")).json()
    assert [row["kind"] for row in full["issues"]] == ["ogg_crc_invalid"]
    assert full["issues"][0]["block"] == (len(payload) - 1) // taf.BLOCK
    positions = (await api.post(CHECK + "?track_pos_taf_validation=true")).json()
    assert positions["issues"][0]["kind"] == "track_position_invalid"
    assert positions["issues"][0]["chapter"] == 2
    assert (await api.post(CHECK)).json()["issues"] == []


async def test_absent_end_marker_keeps_assignment(api: AsyncClient) -> None:
    from grizzlycloud.encode import _page

    payload = b"".join(
        [
            _page([b"OpusHead" + bytes(11)], 7, 0, 0, 2),
            _page([b"OpusTags" + bytes(8)], 7, 1, 0),
            _page([b"audio"], 7, 2, 960),
        ]
    )
    digest = hashlib.sha1(payload, usedforsecurity=False).digest()
    data = taf.build_header(735, len(payload), digest) + payload
    result = await api.post("/api/media", files={"file": ("no-eos.taf", data)})
    assert result.status_code == 201
    key = result.json()["id"]
    linked = await api.put("/api/tags/01ab027804050601", json={"name": "Legacy", "media_id": key})
    assert linked.status_code == 200
    report = (await api.post(ALL)).json()
    assert [issue["kind"] for issue in report["issues"]] == ["ogg_no_eos"]
    assert report["checks"]["pages"] == 3
    with pytest.raises(validation.InvalidPayload):
        validation.full_payload(io.BytesIO(payload), len(payload), bytes(20))
