"""Independent, temporary libraries for import, history and archive round trips."""

import asyncio
import hashlib
import io
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zipfile import ZipFile

import httpx
from grizzlycloud.api import create_app
from grizzlycloud.service import Service, _Play
from grizzlycloud.taf import build_header
from PIL import Image
from sqlalchemy import select

RUID = "0102038afedcba01"
ALIAS = "0102038affffffff"
TAG = "/api/tags/" + RUID
TITLE = "First title"


@asynccontextmanager
async def started(path: Path) -> AsyncIterator[tuple[Service, httpx.AsyncClient]]:
    service = Service(path)
    await service.start()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=create_app(service)), base_url="http://localhost"
        ) as client:
            yield service, client
    finally:
        await service.close()


def photo() -> bytes:
    art = io.BytesIO()
    Image.new("RGB", (70, 60), "navy").save(art, "PNG")
    return art.getvalue()


def sample() -> bytes:
    def page(body: bytes) -> bytes:
        return b"OggS" + bytes(22) + bytes([1, len(body)]) + body

    audio = page(b"OpusHead" + bytes(11)) + page(b"OpusTags") + page(b"sound")
    return (
        build_header(2345, len(audio), hashlib.sha1(audio, usedforsecurity=False).digest()) + audio
    )


def bundle(entries: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with ZipFile(out, "w") as archive:
        for name, value in entries.items():
            archive.writestr(name, value)
    return out.getvalue()


async def setup(client: httpx.AsyncClient) -> str:
    media = await client.post(
        "/api/media", files={"file": ("a.taf", sample())}, data={"title": TITLE}
    )
    key = media.json()["id"]
    result = await client.put(TAG, json={"name": "Maya", "media_id": key})
    assert result.status_code == 200
    return str(key)


async def test_history_immutable_after_rename_and_delete(tmp_path: Path) -> None:
    async with started(tmp_path) as (service, client):
        key = await setup(client)
        await service.record("playback.started", box="a", ruid=RUID)
        await service.record("playback.started", box="a", ruid=RUID)
        await service.record("playback.started", box="b")
        async with service._sessions.begin() as s:
            play = await s.scalar(select(_Play).where(_Play.box == "a"))
            assert play is not None
            play.started = (datetime.now(UTC) - timedelta(seconds=150 + 1)).isoformat()
        await service.record("playback.stopped", box="a", ruid=RUID)
        assert (await client.get("/api/stats?days=0")).status_code == 422
        stats = (await client.get("/api/stats?days=7")).json()
        assert stats["plays"] == 2 and len(stats["days"]) == 7 and stats["minutes"] == 3
        assert stats["titles"] == [{"title": TITLE, "plays": 1}]
        url = f"/api/media/{key}"
        assert (await client.patch(url, json={"title": "New"})).json()["title"] == "New"
        assert (await client.delete(url)).status_code == 409
        assert (await client.delete(TAG)).status_code == 204
        assert (await client.delete(url)).status_code == 204
        assert (await client.get(url + "/download")).status_code == 404
        history = (
            await client.get("/api/history", params={"box": "a", "ruid": RUID, "limit": 1})
        ).json()
        assert history[0]["kind"] == "playback.stopped"
        rest = (
            await client.get(
                "/api/history",
                params={"before": history[0]["id"], "kind": "playback.started", "box": "a"},
            )
        ).json()
        assert rest[0]["title"] == TITLE and rest[0]["media_id"] == key


async def test_restore_and_privacy(tmp_path: Path) -> None:
    async with started(tmp_path / "main") as (service, client):
        key = await setup(client)
        await service.record("box.seen", box="DO_NOT_INCLUDE")
        for name in ("secret.token", "test.pem", "integrations.private"):
            (service.data_dir / name).write_text("DO_NOT_INCLUDE")
        url = f"/api/media/{key}"
        image = {"file": ("cover.png", photo())}
        assert (
            await client.post(TAG + "/image", files={"file": ("bad.jpg", b"bad")})
        ).status_code == 422
        assert (await client.post(TAG + "/image", files=image)).status_code == 200
        assert (await client.put(url + "/cover", files=image)).status_code == 200
        assert (
            await client.patch(
                url + "/details", json={"artist": "Author", "chapter_titles": ["Hello"]}
            )
        ).status_code == 200
        original = (await client.get(TAG + "/image")).content
        assert original.startswith(b"\xff\xd8")
        backup = await client.get("/api/backup")
        assert backup.status_code == 200
        raw = backup.content
        assert b"DO_NOT_INCLUDE" not in raw
        with ZipFile(io.BytesIO(raw)) as archive:
            entries = {p: archive.read(p) for p in archive.namelist()}
        assert len(entries) == 4
        assert (await client.delete(TAG + "/image")).status_code == 200
        assert (await client.get(TAG + "/image")).status_code == 404
    async with started(tmp_path / "other") as (service, client):
        for name in (f"media/{key}.taf", f"covers/{key}.jpg"):
            damaged = bundle({**entries, name: b"broken"})
            response = await client.post(
                "/api/restore?preview=false", files={"file": ("corrupt.zip", damaged)}
            )
            assert response.status_code == 422
            assert not (await service.state()).tags
        invalid = json.loads(entries["manifest.json"])
        invalid["media"][key]["created_at"] = "not a timestamp"
        broken = bundle({**entries, "manifest.json": json.dumps(invalid).encode()})
        assert (
            await client.post("/api/restore", files={"file": ("bad.zip", broken)})
        ).status_code == 422
        assert not list(service._files.iterdir())
        data = {"file": ("library.zip", raw)}
        preview = await client.post("/api/restore", files=data)
        assert preview.status_code == 200, preview.text
        assert preview.json()["images"] == 2 and not (await service.state()).media
        restore = await client.post("/api/restore?preview=false", files=data)
        assert restore.json() == preview.json()
        assert (await client.get(TAG + "/image")).content == original
        assert (await client.get(url + "/cover")).content == original
        assert (await client.get(url + "/details")).json()["artist"] == "Author"
        assert (await client.get(url + "/download")).content == sample()
        assert (await service.state()).tags[0].name == "Maya"
        await client.put(TAG, json={"name": "Edited"})
        repeated = (await client.post("/api/restore?preview=false", files=data)).json()
        assert repeated["tags"] == repeated["media"] == repeated["images"] == 0
        assert repeated == (await client.post("/api/restore", files=data)).json()
        label = f"{TITLE} ({key[:12]})"
        assert set(repeated["conflicts"]) == {
            f"{label}: existing title kept",
            f"{label}: title details skipped",
            f"{label}: cover skipped",
            f"{RUID}: existing assignment kept",
            f"{RUID}: tag picture skipped",
        }
        assert (await service.state()).tags[0].name == "Edited"


async def test_original_sibling_bug_and_missing_source(tmp_path: Path) -> None:
    async with started(tmp_path) as (service, client):
        lib = "album/Song.taf"
        raw = bundle(
            {
                "vm/data/library/" + lib: sample(),
                "vm/data/content/0102038A/FFFFFFFF.json": json.dumps(
                    {"source": "http://example.test/unavailable", "cloud_auth": "private"}
                ).encode(),
                "vm/data/content/0102038A/FEDCBA01.json": json.dumps(
                    {"source": "lib://" + lib}
                ).encode(),
                "vm/data/content/0102038A/02200013": sample(),
                "vm/certs/secret.pem": b"secret",
            }
        )
        url = "/api/import/teddycloud"
        body = {"file": ("references.zip", raw)}
        report = (await client.post(url, files=body)).json()
        assert report["tags"] == 3 and report["media"] == 1 and len(report["warnings"]) >= 2
        assert not (await service.state()).media
        assert (await client.post(url + "?preview=false", files=body)).status_code == 200
        tags = {t.ruid: t.media_id for t in (await service.state()).tags}
        assert tags[RUID] and tags[ALIAS] is None
        assert tags[RUID] == tags["0102038a02200013"]
        assert b"private" not in (await client.get("/api/backup")).content
        bad = bundle({"../../invalid": b"", "library/test.taf": sample()})
        assert (await client.post(url, files={"file": ("bad.zip", bad)})).status_code == 422
        assert not (tmp_path.parent / "invalid").exists()


async def test_duplicate_upload_and_image_lifetime(tmp_path: Path) -> None:
    async with started(tmp_path) as (service, client):
        ids = await asyncio.gather(*(setup(client) for _ in range(4)))
        assert len(set(ids)) == 1
        await client.put("/api/tags/" + ALIAS, json={"name": "second"})
        for key in [RUID, ALIAS]:
            await client.post(f"/api/tags/{key}/image", files={"file": ("photo.png", photo())})
        await client.delete(TAG)
        assert (await client.get("/api/tags/" + ALIAS + "/image")).status_code == 200
        await client.delete("/api/tags/" + ALIAS)
        assert not list((service.data_dir / "figures").iterdir())


async def test_integrity_scan_is_read_only(tmp_path: Path) -> None:
    async with started(tmp_path) as (service, client):
        key = await setup(client)
        url = "/api/library/check"
        assert (await client.post(url)).json() == {"media": 1, "tags": 1, "images": 0, "issues": []}
        await client.put("/api/tags/" + ALIAS, json={"name": "Possible sibling"})
        assert (await client.post(url)).json()["issues"][0]["kind"] == "suspect_uid"
        image = {"file": ("image.png", photo())}
        await client.post(TAG + "/image", files=image)
        await client.put(f"/api/media/{key}/cover", files=image)
        content = service._files / f"{key}.taf"
        content.write_bytes(sample()[:-1] + b"z")
        for folder in ("figures", "covers"):
            next((tmp_path / folder).glob("*.jpg")).write_bytes(b"damaged")
        check = (await client.post(url)).json()
        assert {i["kind"] for i in check["issues"]} == {
            "audio_invalid",
            "suspect_uid",
            "missing_assignment",
            "image_invalid",
            "cover_invalid",
        }
        assert check["images"] == 2
        assert (await client.get("/api/backup")).status_code == 409
        assert content.read_bytes().endswith(b"z")
        assert len((await service.state()).tags) == 2


async def test_custom_figures_merge_cover_and_cleanup(tmp_path: Path) -> None:
    row = {"model": "demo-23", "title": "Jungle", "language": "de", "tracks": ["Walking"]}
    async with started(tmp_path / "main") as (_, client):
        key = await setup(client)
        r = await client.post(
            "/api/catalog/import", files={"file": ("custom.json", json.dumps([row]).encode())}
        )
        assert r.status_code == 200, r.text
        fid = (await client.get("/api/catalog")).json()["items"][0]["id"]
        root = "/api/catalog/" + fid
        assert (await client.put(root + "/override", json={"title": "Forest"})).status_code == 200
        await client.put(root + "/cover", files={"file": ("pic.png", photo())})
        cover = (await client.get(root + "/cover")).content
        assert cover.startswith(b"\xff\xd8")
        for path in ("tags/" + RUID, "media/" + key):
            assert (
                await client.put("/api/catalog/" + path, json={"figure_id": fid})
            ).status_code == 204
        archive = (await client.get("/api/backup")).content
        with ZipFile(io.BytesIO(archive)) as f:
            entries = {p: f.read(p) for p in f.namelist()}
        assert len(json.loads(entries["personal.json"])["links"]) == 2
        await client.delete(TAG)
        await client.delete("/api/media/" + key)
        deleted = (await client.get("/api/catalog/links")).json()
        assert deleted["explicit_tags"] == deleted["explicit_media"] == []
        only_figures = (await client.get("/api/backup")).content
    async with started(tmp_path / "other") as (service, client):
        corrupt = bundle({**entries, "personal.json": b"{}"})
        assert (
            await client.post("/api/restore?preview=false", files={"file": ("bad.zip", corrupt)})
        ).status_code == 422
        assert not (await service.state()).tags
        images = {"file": ("figures.zip", only_figures)}
        preview = await client.post("/api/restore", files=images)
        assert preview.json()["figures"] == 3 and not preview.json()["media"]
        assert (await client.get("/api/catalog")).json()["total"] == 0
        assert (await client.post("/api/restore?preview=false", files=images)).status_code == 200
        assert (await client.get(root)).json()["title"] == "Forest"
        assert (await client.get(root + "/cover")).content == cover
        await client.put(root + "/override", json={"title": "Keep my title"})
        full = {"file": ("library.zip", archive)}
        preview_full = (await client.post("/api/restore", files=full)).json()
        assert preview_full["figures"] == 2  # Only the two links are missing.
        assert set(preview_full["conflicts"]) == {
            f"{fid}: existing figure kept",
            f"{fid}: existing figure picture kept",
            f"{fid}: existing figure override kept",
        }
        assert not (await service.state()).tags
        assert (await client.post("/api/restore?preview=false", files=full)).json() == preview_full
        repeated = (await client.post("/api/restore?preview=false", files=full)).json()
        assert repeated["figures"] == 0
        assert f"{key}: existing figure link kept" in repeated["conflicts"]
        assert f"{RUID}: existing figure link kept" in repeated["conflicts"]
        choices = (await client.get("/api/catalog/links")).json()
        assert choices["tags"][RUID]["title"] == "Keep my title"
        assert choices["media"][key]["id"] == fid
        assert choices["explicit_tags"] == [RUID]


async def test_zip_duplicate_and_missing_figure_link_targets(tmp_path: Path) -> None:
    links = [
        {"kind": "tag", "key": RUID, "model": "imported"},
        {"kind": "tag", "key": RUID, "model": "duplicate"},
        {"kind": "tag", "key": ALIAS, "model": "orphan"},
    ]
    personal = json.dumps({"links": links}).encode()
    manifest = {
        "format": "grizzlycloud-library-v1",
        "personal_sha256": hashlib.sha256(personal).hexdigest(),
        "tags": {RUID: {"name": "Test"}},
    }
    raw = bundle({"manifest.json": json.dumps(manifest).encode(), "personal.json": personal})
    files = {"file": ("sample.zip", raw)}
    async with started(tmp_path) as (service, client):
        preview = (await client.post("/api/restore", files=files)).json()
        assert preview["figures"] == preview["tags"] == 1
        assert preview["conflicts"] == [
            f"{RUID}: existing figure link kept",
            f"{ALIAS}: figure link target missing from archive",
        ]
        assert not (await service.state()).tags
        assert (await client.post("/api/restore?preview=false", files=files)).json() == preview
        with ZipFile(io.BytesIO((await client.get("/api/backup")).content)) as archive:
            restored = json.loads(archive.read("personal.json"))["links"]
            assert len(restored) == 1 and restored[0]["model"] == "imported"


async def test_teddy_model_before_catalog_and_box_identification(tmp_path: Path) -> None:
    async with started(tmp_path) as (service, client):
        raw = bundle(
            {"content/0102038A/FEDCBA01.json": b'{"tonie_model":"toy-01","auth":"ignore-me"}'}
        )
        imported = await client.post(
            "/api/import/teddycloud?preview=false", files={"file": ("old.zip", raw)}
        )
        assert imported.json()["figures"] == 1
        await service.observe(ALIAS)
        await service.record("playback.audio_id", box="test", ruid=ALIAS, detail="8888")
        figures = [
            {"model": "toy-01", "title": "Toy"},
            {"model": "other", "title": "Paper boat", "audio_id": [8888]},
        ]
        response = await client.post(
            "/api/catalog/import", files={"file": ("choices.json", json.dumps(figures).encode())}
        )
        assert response.status_code == 200
        links = (await client.get("/api/catalog/links")).json()
        assert links["tags"][RUID]["title"] == "Toy"
        assert links["tags"][ALIAS]["title"] == "Paper boat"
        assert links["explicit_tags"] == [RUID]
        await client.delete("/api/tags/" + ALIAS)
        await service.observe(ALIAS)
        assert ALIAS not in (await client.get("/api/catalog/links")).json()["tags"]
        assert b"ignore-me" not in (await client.get("/api/backup")).content
