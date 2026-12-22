"""Exercise TAP interchange using only synthetic audio and disposable library files."""

import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from grizzlycloud.api import create_app
from grizzlycloud.playlists import MAX_TAP, Index, Source
from grizzlycloud.service import Service
from httpx import ASGITransport, AsyncClient
from test_media_jobs import _finish, _tone, _upload

PREVIEW = "/api/playlists/tap/preview"
COMPILE = "/api/jobs/playlist"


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


async def _compile(api: AsyncClient, spec: dict[str, Any]) -> str:
    queued = await api.post(COMPILE, json=spec)
    assert queued.status_code == 202
    job = await _finish(api, queued.json())
    assert job["status"] == "completed"
    return str(job["media_id"])


async def test_tap_round_trip(api: AsyncClient) -> None:
    a = await _upload(api, "Flute.wav", _tone(220))
    b = await _upload(api, "Drum.wav", _tone(330))
    media = (await api.get("/api/state")).json()["media"]
    ids = {item["id"]: item["audio_id"] for item in media}
    flute = f"lib://by/audioID/{ids[a]}.taf"
    document = {
        "type": "tap",
        "audio_id": 4294967295,
        "name": "Matinée",
        "filepath": "lib://by/tapID/ignored.taf",
        "files": [
            {"name": "Overture", "filepath": flute},
            {"name": "Interlude", "filepath": "lib://archive/drum.mp3"},
            {"name": "Encore", "filepath": flute},
        ],
    }
    preview = await api.post(PREVIEW, content=json.dumps(document).encode("utf-8-sig"))
    assert preview.status_code == 200 and "ignored" not in preview.text
    result = preview.json()
    tracks = result["tracks"]
    assert [row["match"] for row in tracks] == ["audio_id", "title", "audio_id"]
    assert [row["media_id"] for row in tracks] == [a, b, a]
    assert len((await api.get("/api/jobs")).json()) == 2

    spec = {
        "title": result["name"],
        "media_ids": [row["media_id"] for row in tracks],
        "chapter_titles": [row["name"] for row in tracks],
    }
    key = await _compile(api, spec)
    export = await api.get(f"/api/media/{key}/tap")
    assert export.status_code == 200 and ".tap" in export.headers["content-disposition"]
    assert export.json() == {
        **document,
        "audio_id": 0,
        "filepath": f"lib://by/tapID/{key}.taf",
        "files": [
            {"name": "Overture", "filepath": flute},
            {"name": "Interlude", "filepath": f"lib://by/audioID/{ids[b]}.taf"},
            {"name": "Encore", "filepath": flute},
        ],
    }
    repeated = (await api.post(PREVIEW, content=export.content)).json()["tracks"]
    assert [row["media_id"] for row in repeated] == [a, b, a]
    assert [row["name"] for row in repeated] == spec["chapter_titles"]
    another = await _compile(api, {**spec, "chapter_titles": ["A", "B", "C"]})
    assert another != key
    assert (await api.get(f"/api/media/{key}/tap")).json() == export.json()
    assert (await api.get(f"/api/media/{a}/tap")).status_code == 422
    assert (await api.get("/api/media/missing/tap")).status_code == 404
    assert (await api.delete(f"/api/media/{a}")).status_code == 204
    assert (await api.get(f"/api/media/{key}/tap")).status_code == 409
    assert (await api.get(f"/api/media/{key}/download")).status_code == 200
    assert (await api.post(PREVIEW, content=export.content)).json()["tracks"][0][
        "match"
    ] == "missing"


async def test_folder_disambiguation(api: AsyncClient) -> None:
    a = await _upload(api, "Lake.wav", _tone(330))
    await _upload(api, "Lake.wav", _tone(440))
    rev = (await api.get("/api/folders")).json()["revision"]
    tree = (
        await api.post("/api/folders", json={"revision": rev, "parent_id": None, "name": "Winter"})
    ).json()
    response = await api.post(
        "/api/folders/move",
        json={
            "revision": tree["revision"],
            "folder_id": tree["folders"][0]["id"],
            "media_ids": [a],
        },
    )
    assert response.status_code == 200
    result = await api.post(
        PREVIEW,
        json={
            "type": "tap",
            "files": [{"filepath": "lib://Lake.mp3"}, {"filepath": "lib://winter/LAKE.taf"}],
        },
    )
    first, second = result.json()["tracks"]
    assert first["media_id"] is None and first["match"] == "ambiguous"
    assert second["media_id"] == a and second["match"] == "folder"


def test_audio_id_collision() -> None:
    index = Index()
    index.add("a" * 64, 42, "First", "")
    index.add("b" * 64, 42, "Other", "")
    result = index.resolve(Source(filepath="lib://by/audioID/42.taf", name="First"))
    assert result.match == "ambiguous" and result.media_id is None
    precise = index.resolve(Source(filepath=f"lib://by/sha256/{'b' * 64}.taf"))
    assert precise.match == "digest" and precise.media_id == "b" * 64


async def test_untrusted_references_are_never_returned_or_followed(api: AsyncClient) -> None:
    paths = [
        "https://user:secret@example.invalid/episode.mp3?token=private",
        "file:///example/episode.mp3",
        "lib://../episode.mp3",
        "lib://%2e%2e/episode.mp3",
        "lib://example/episode.mp3#fragment",
        "lib://private@server/episode.mp3",
        r"lib://..\episode.mp3",
        "lib://0123456789ABCDEF/song.taf",
        "lib://episode.mp3?password=secret",
    ]
    doc = {
        "type": "tap",
        "name": "https://example.invalid",
        "filepath": "file:///private",
        "auth": "secret",
        "device": "private",
        "files": [{"name": "token=secret", "filepath": path} for path in paths],
    }
    preview = await api.post(PREVIEW, json=doc)
    assert preview.status_code == 200
    assert preview.json() == {
        "name": "",
        "tracks": [{"name": "", "filename": "", "media_id": None, "match": "blocked"}] * len(paths),
    }
    assert not (await api.get("/api/jobs")).json()


async def test_bounded_validation_and_no_error_echo(api: AsyncClient) -> None:
    assert (await api.post(PREVIEW, content=b" " * (MAX_TAP + 1))).status_code == 413
    for bad in [b"\xff", b"[" * 1500, b'{"type":"tap","type":"tap","files":[{"filepath":"x"}]}']:
        assert (await api.post(PREVIEW, content=bad)).status_code == 422
    row = {"filepath": "lib://Song.taf"}
    invalid_cases: list[dict[str, object]] = [
        {"type": "playlist"},
        {"audio_id": -1},
        {"audio_id": True},
        {"audio_id": 2**32},
        {"files": []},
        {"files": [row] * 100},
        {"files": [{"name": "Missing path"}]},
    ]
    for invalid in invalid_cases:
        result = await api.post(
            PREVIEW, json={"type": "tap", "name": "private", "files": [row], **invalid}
        )
        assert result.status_code == 422 and "private" not in result.text
    for names in [[], ["A", "B"], [" "]]:
        result = await api.post(
            COMPILE,
            json={
                "title": "Bad",
                "media_ids": ["a" * 64],
                "chapter_titles": names,
            },
        )
        assert result.status_code == 422
