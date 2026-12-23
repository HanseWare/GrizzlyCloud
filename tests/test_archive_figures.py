"""Offline migration of synthetic personal figure catalogs and ZIP-local pictures."""

import io
import json
from collections.abc import Mapping
from pathlib import Path
from zipfile import ZipFile

import pytest
from grizzlycloud import archive, media_catalog
from PIL import Image
from test_management import RUID, bundle, photo, sample, started

URL = "/api/import/teddycloud"
APPLY = URL + "?preview=false"
CATALOG = "backup/config/tonies.custom.json"
ART = "backup/data/www/custom_img/"
ROW = {
    "model": "BOAT",
    "title": "The Paper Boat",
    "audio_id": ["2345"],
    "pic": "/custom_img/Blue%20Boat.png?version=1",
}


def figures(*rows: Mapping[str, object]) -> bytes:
    return json.dumps(rows).encode("utf-8-sig")


async def test_custom_figure_import_and_reimport(tmp_path: Path) -> None:
    raw = bundle(
        {
            CATALOG: figures({**ROW, "auth": "sensitive"}),
            ART + "Blue Boat.PNG": photo(),
            "backup/data/library/Boat.taf": sample(),
            "backup/data/content/0102038A/FEDCBA01.json": json.dumps(
                {"tonie_model": "BOAT", "source": "lib://Boat.taf"}
            ).encode(),
        }
    )
    files = {"file": ("sample.zip", raw)}
    async with started(tmp_path) as (service, client):
        preview = (await client.post(URL, files=files)).json()
        assert preview["tags"] == preview["media"] == preview["images"] == 1
        assert preview["figures"] == 3  # Model hint, record and image.
        assert not preview["conflicts"] and not preview["warnings"]
        assert not (await service.state()).tags
        assert (await client.get("/api/catalog")).json()["total"] == 0
        assert (await client.post(APPLY, files=files)).json() == preview
        links = (await client.get("/api/catalog/links")).json()
        tag = links["tags"][RUID]
        media = (await service.state()).media[0]
        assert links["media"][media.id] == tag
        assert tag["cover_custom"] and tag["title"] == ROW["title"]
        response = await client.get(tag["cover_url"])
        assert response.headers["content-type"] == "image/jpeg"
        assert Image.open(io.BytesIO(response.content)).size == (70, 60)
        with ZipFile(io.BytesIO((await client.get("/api/backup")).content)) as backup:
            personal = backup.read("personal.json")
            assert b"sensitive" not in personal and b"custom_img" not in personal
            assert json.loads(personal)["records"][tag["id"]]["pic"] == ""

        # A conflicting custom record and broken or mismatched replacement cannot win.
        other = io.BytesIO()
        Image.new("RGB", (20, 20), "red").save(other, "JPEG")
        raw = bundle(
            {
                CATALOG: figures({**ROW, "title": "Replacement"}),
                ART + "Blue Boat.png": other.getvalue(),
            }
        )
        repeated = (await client.post(APPLY, files={"file": ("new.zip", raw)})).json()
        assert repeated["images"] == repeated["figures"] == 0
        assert len(repeated["conflicts"]) == 2
        assert (await client.get(tag["cover_url"])).content == response.content
        assert (await client.get("/api/catalog")).json()["items"][0]["title"] == ROW["title"]


async def test_picture_references_are_local_to_the_export(tmp_path: Path) -> None:
    refs = [
        "https://example.invalid/custom_img/blue.png?token=private",
        "//example.invalid/custom_img/blue.png",
        "/custom_img/%2e%2e/custom_img/blue.png",
        "/custom_img/..%5cblue.png",
        "/custom_img/missing.jpg",
        "/custom_img/broken.jpg",
        "/custom_img/other.png",
    ]
    rows = [{"model": f"X-{i}", "title": "Bird", "pic": ref} for i, ref in enumerate(refs)]
    raw = bundle(
        {
            CATALOG: figures(*rows),
            ART + "blue.png": photo(),
            ART + "broken.jpg": b"broken",
            "different/data/www/custom_img/other.png": photo(),
        }
    )
    async with started(tmp_path) as (_, client):
        reply = await client.post(APPLY, files={"file": ("sample.zip", raw)})
        report = reply.json()
        assert report["images"] == 0
        assert report["figures"] == len(report["warnings"]) == len(refs)
        assert "private" not in reply.text
        assert b"example.invalid" not in (await client.get("/api/backup")).content
        assert (await client.get("/api/catalog/preload")).json()["cached"] == 0


async def test_custom_variants_and_ambiguous_sources(tmp_path: Path) -> None:
    one = {**ROW, "language": "de"}
    two = {**ROW, "language": "en", "pic": ""}
    entries = {CATALOG: figures(one, two), ART + "Blue Boat.png": photo()}
    async with started(tmp_path) as (_, client):
        for extra in (
            {"second/config/tonies.custom.json": figures(ROW)},
            {"backup/custom_img/Blue Boat.png": photo()},
            {CATALOG: figures(ROW, {**ROW, "pic": "custom_img/other.png"})},
        ):
            data = bundle({**entries, **extra})
            reply = await client.post(APPLY, files={"file": ("sample.zip", data)})
            assert reply.status_code == 422
        assert (await client.get("/api/catalog")).json()["total"] == 0
        data = bundle(entries)
        result = await client.post(APPLY, files={"file": ("sample.zip", data)})
        assert result.json()["images"] == 1
        variants = (await client.get("/api/catalog")).json()["items"]
        assert {r["language"]: r["cover_custom"] for r in variants} == {"de": True, "en": False}


async def test_repeated_references_read_one_member_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = 0
    normalize = media_catalog.normalize_image

    def count(raw: bytes, *, jpeg_only: bool = False, figure: bool = False) -> bytes:
        nonlocal calls
        if figure:
            calls += 1
        return normalize(raw, jpeg_only=jpeg_only, figure=figure)

    monkeypatch.setattr(media_catalog, "normalize_image", count)
    rows = [{**ROW, "model": f"BOAT-{i}"} for i in range(8)]
    raw = bundle({CATALOG: figures(*rows), ART + "Blue Boat.png": photo()})
    async with started(tmp_path) as (_, client):
        reply = await client.post(URL, files={"file": ("sample.zip", raw)})
        assert reply.json()["images"] == len(rows)
        assert calls == 1


async def test_personal_import_budget(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(archive, "MAX_PERSONAL", 512)
    data = bundle({CATALOG: figures(ROW), ART + "Blue Boat.png": photo()})
    async with started(tmp_path) as (_, client):
        result = await client.post(APPLY, files={"file": ("sample.zip", data)})
        assert result.status_code == 422
        assert (await client.get("/api/catalog")).json()["total"] == 0
        empty = bundle({CATALOG: b"[]", "library/music.taf": sample()})
        result = await client.post(APPLY, files={"file": ("sample.zip", empty)})
        assert result.json()["media"] == 1 and not result.json()["figures"]
