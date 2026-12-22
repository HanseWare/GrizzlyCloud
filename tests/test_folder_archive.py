"""Exercise portable paths, merge safety, and nested reference imports."""

import io
import json
from pathlib import Path
from zipfile import ZipFile

import pytest
from httpx import AsyncClient
from test_management import bundle, sample, setup, started


async def create(client: AsyncClient, label: str, parent: str | None = None) -> str:
    rev = (await client.get("/api/folders")).json()["revision"]
    response = await client.post(
        "/api/folders", json={"revision": rev, "name": label, "parent_id": parent}
    )
    assert response.status_code == 200
    return next(row["id"] for row in response.json()["folders"] if row["name"] == label)


async def test_nested_import_restore_and_repeated_merge(tmp_path: Path) -> None:
    raw = bundle({"vm/library/Märchen/Neue Folgen/story.TAF": sample()})
    async with started(tmp_path / "source") as (_, client):
        body = {"file": ("sample.zip", raw)}
        url = "/api/import/teddycloud"
        preview = (await client.post(url, files=body)).json()
        assert preview["folders"] == 2 and preview["placements"] == 1
        assert not (await client.get("/api/folders")).json()["folders"]
        assert (await client.post(url + "?preview=false", files=body)).json() == preview
        await create(client, "Empty")
        source = (await client.get("/api/folders")).json()
        media_id = next(iter(source["assignments"]))
        archive = (await client.get("/api/backup")).content
        with ZipFile(io.BytesIO(archive)) as zip_file:
            manifest = zip_file.read("manifest.json")
            assert json.loads(manifest)["format"] == "grizzlycloud-library-v2"
            assert all(row["id"].encode() not in manifest for row in source["folders"])
    async with started(tmp_path / "target") as (_, client):
        parent = await create(client, "MÄRCHEN")
        data = {"file": ("backup.zip", archive)}
        url = "/api/restore?preview=false"
        report = (await client.post(url, files=data)).json()
        assert report["folders"] == 2 and report["placements"] == 1
        state = (await client.get("/api/folders")).json()
        by_id = {row["id"]: row for row in state["folders"]}
        child = by_id[state["assignments"][media_id]]
        assert child["parent_id"] == parent and child["name"] == "Neue Folgen"
        assert len(by_id) == 3
        repeated = (await client.post(url, files=data)).json()
        assert not (repeated["placements"] or repeated["folders"])
        assert len(repeated["conflicts"]) == 5
        assert f"{media_id[:12]}: existing folder assignment kept" in repeated["conflicts"]
        assert "Märchen/Neue Folgen: existing folder kept" in repeated["conflicts"]
        await client.post(
            "/api/folders/move",
            json={"revision": state["revision"], "folder_id": parent, "media_ids": [media_id]},
        )
        assert (await client.post(url, files=data)).json()["conflicts"] == repeated["conflicts"]
        assert (await client.get("/api/folders")).json()["assignments"][media_id] == parent


async def test_empty_and_legacy_archives(tmp_path: Path) -> None:
    async with started(tmp_path / "source") as (_, client):
        await create(client, "Empty")
        raw = (await client.get("/api/backup")).content
    async with started(tmp_path / "target") as (_, client):
        report = (
            await client.post("/api/restore?preview=false", files={"file": ("empty.zip", raw)})
        ).json()
        assert report["folders"] == 1 and not report["media"]
        assert (await client.get("/api/folders")).json()["folders"][0]["name"] == "Empty"
    async with started(tmp_path / "legacy") as (_, client):
        await setup(client)
        old = (await client.get("/api/backup")).content
        with ZipFile(io.BytesIO(old)) as archive:
            document = json.loads(archive.read("manifest.json"))
            assert "tree" not in document and document["format"] == "grizzlycloud-library-v1"


@pytest.mark.parametrize(
    "tree",
    [
        {"folders": [{"name": "Cycle", "parent": 0}]},
        {"folders": [{"name": "../escape"}]},
        {"folders": [{"name": "Foo"}, {"name": "FOO"}]},
        {"folders": [{"name": "A", "parent": i - 1 if i else None} for i in range(13)]},
        {"folders": [{"name": "A"}], "placements": {"a" * 64: 0}},
        {"folders": [{"name": "A", "parent": False}]},
    ],
)
async def test_malformed_tree_fails_without_writes(tmp_path: Path, tree: dict[str, object]) -> None:
    raw = bundle(
        {"manifest.json": json.dumps({"format": "grizzlycloud-library-v2", "tree": tree}).encode()}
    )
    async with started(tmp_path) as (_, client):
        reply = await client.post(
            "/api/restore?preview=false", files={"file": ("invalid.zip", raw)}
        )
        assert reply.status_code == 422
        assert not (await client.get("/api/folders")).json()["folders"]


async def test_unsupported_teddy_path_still_imports_audio(tmp_path: Path) -> None:
    raw = bundle({"library/" + "a/" * 13 + "story.taf": sample()})
    async with started(tmp_path) as (_, client):
        result = await client.post(
            "/api/import/teddycloud?preview=false", files={"file": ("old.zip", raw)}
        )
        assert result.status_code == 200
        report = result.json()
        assert report["media"] == 1 and report["warnings"] and not report["folders"]
