"""Synthetic catalogs and generated images only. No public traffic in this suite."""

import asyncio
import hashlib
import io
import json
import wave
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from grizzlycloud import figures
from grizzlycloud import figures_fetch as network
from grizzlycloud import figures_store as store
from grizzlycloud.api import create_app
from grizzlycloud.figures_catalog import DEFAULT_URL, parse
from grizzlycloud.service import Service
from httpx import ASGITransport, AsyncClient
from PIL import Image

API = "/api/catalog"
TAG = "cdab100080112233"
TAG2 = "cdab100080112244"
PUBLIC = "https://catalog.invalid/figures.json"
PIC = "https://images.invalid/example.jpg"


def test_transparent_figure_crop_and_white_matte() -> None:
    from grizzlycloud.media_catalog import normalize_image

    raw = io.BytesIO()
    image = Image.new("RGBA", (144, 130), (0, 0, 0, 0))
    image.paste((0, 0, 0, 128), (30, 30, 90, 100))
    image.paste((255, 0, 0, 255), (40, 50, 80, 90))
    image.save(raw, "PNG")
    with Image.open(io.BytesIO(normalize_image(raw.getvalue(), figure=True))) as cover:
        assert cover.size == (60, 70)
        pixel = cover.convert("RGB").getpixel((4, 4))
        assert isinstance(pixel, tuple) and all(120 <= x <= 135 for x in pixel)
    with Image.open(io.BytesIO(normalize_image(raw.getvalue()))) as original:
        assert original.size == image.size
        corner = original.convert("RGB").getpixel((0, 0))
        assert isinstance(corner, tuple) and min(corner) >= 250


def _v1() -> list[dict[str, Any]]:
    return [
        {
            "model": "B-2",
            "series": "Bücher",
            "episodes": "Über den See",
            "language": "de-de",
            "tracks": ["Intro", "Finale"],
            "audio_id": ["300"],
            "pic": PIC,
            "category": "story",
        },
        {
            "model": "A-1",
            "title": "Paper Boat",
            "language": "en-us",
            "audio_id": [200],
            "category": "book",
        },
    ]


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (64, 80), "orange").save(buf, "PNG")
    return buf.getvalue()


def _wave() -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
        w.writeframes(bytes(48000))
    return buf.getvalue()


async def _import(api: AsyncClient, content: Any) -> dict[str, Any]:
    response = await api.post(API + "/import", files={"file": ("custom.json", json.dumps(content))})
    assert response.status_code == 200, response.text
    return dict(response.json())


@pytest.fixture
async def service(tmp_path: Path) -> AsyncIterator[Service]:
    instance = Service(tmp_path)
    await instance.start()
    try:
        yield instance
    finally:
        await instance.close()


@pytest.fixture
async def api(service: Service) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(
        transport=ASGITransport(app=create_app(service)), base_url="http://localhost"
    ) as client:
        yield client


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbid() -> None:
        raise AssertionError("Unexpected network access")

    monkeypatch.setattr(network, "_connector", forbid)


async def test_custom_upload_filters_and_variants(api: AsyncClient, service: Service) -> None:
    empty = (await api.get(API + "/status")).json()
    assert not empty["online_covers"] and empty["auto_update_hours"] == 0 and empty["total"] == 0
    status = await _import(api, _v1())
    assert status["total"] == status["custom"] == 2
    assert status["languages"] == ["de-de", "en-us"]
    assert status["categories"] == ["book", "story"]
    found = (
        await api.get(
            API,
            params={"q": "see bucher", "language": "DE-DE", "category": "story", "audio_id": 300},
        )
    ).json()
    assert found["total"] == 1 and found["items"][0]["tracks"] == ["Intro", "Finale"]
    assert found["items"][0]["cover_url"] is None
    assert (await api.get(API + "?audio_id=0")).json()["total"] == 0
    assert (await api.get(API + "?limit=1&offset=1")).json()["items"][0]["model"] == "B-2"
    assert (await api.get(API + "?limit=101")).status_code == 422
    await service.close()
    await service.start()
    assert (await api.get(API + "/status")).json() == status
    edition: dict[str, Any] = {
        "article": "12-03",
        "data": [
            {
                "series": "Book",
                "episode": "Early edition",
                "track-desc": ["One"],
                "ids": [{"audio-id": 77, "hash": "1" * 40}],
            },
            {"series": "Book", "episode": "Second edition", "track-desc": ["Two"]},
            {"series": "Book", "episode": "Second edition", "track-desc": ["Three"]},
        ],
    }
    status = await _import(api, [edition])
    assert status["total"] == 5
    initial = (await api.get(API + "?q=book")).json()["items"]
    assert len(initial) == 3
    edition["data"].reverse()
    assert (await _import(api, [edition]))["total"] == 5
    assert (await api.get(API + "?q=book")).json()["items"] == initial


@pytest.mark.parametrize(
    "payload",
    [
        b"not-json",
        b"[]",
        b"[null]",
        b"{}",
        b"[1]",
        b'[{"title":"Missing model"}]',
        b'[{"model":"bad","title":"Invalid","audio_id":[-1]}]',
        b'[{"model":"bad","title":"Invalid","tracks":"not a list"}]',
        b'[{"model":"bad","title":"Invalid","audio_id":["4294967296"]}]',
    ],
)
async def test_invalid_upload_is_atomic(api: AsyncClient, payload: bytes) -> None:
    await _import(api, _v1())
    result = await api.post(API + "/import", files={"file": ("bad.json", payload)})
    assert result.status_code == 422
    assert (await api.get(API)).json()["total"] == 2


async def test_refresh_and_offline_overrides(
    api: AsyncClient, monkeypatch: pytest.MonkeyPatch, service: Service
) -> None:
    requests = []

    async def download(url: str, etag: str | None) -> tuple[bytes | None, str | None]:
        requests.append((url, etag))
        if "unavailable" in url:
            raise network.DownloadError("Unavailable")
        if "invalid-data" in url:
            return b"[]", None
        if etag:
            return None, etag
        return json.dumps(_v1()).encode(), '"v1"'

    monkeypatch.setattr(network, "fetch_json", download)
    status = (await api.post(API + "/refresh")).json()
    assert status["total"] == 2 and status["custom"] == 0 and status["source_url"] == DEFAULT_URL
    assert (await api.post(API + "/refresh", json={})).status_code == 200
    assert requests == [(DEFAULT_URL, None), (DEFAULT_URL, '"v1"')]
    entry = (await api.get(API + "?q=A-1")).json()["items"][0]
    url = API + "/" + entry["id"]
    assert (await api.delete(url)).status_code == 409
    assert (await api.put(url + "/override", json={"title": "New"})).json()["overridden"]
    custom = (await api.put(url + "/override", json={"series": "Collection"})).json()
    assert custom["title"] == "New" and custom["audio_ids"] == [200]
    assert (await api.post(API + "/refresh", json={"url": PUBLIC})).status_code == 200
    assert requests[-1] == (PUBLIC, None)
    assert (await api.get(url)).json() == custom
    for where, code in [("unavailable", 502), ("invalid-data", 422)]:
        resp = await api.post(API + "/refresh", json={"url": PUBLIC + "/" + where})
        assert resp.status_code == code
        after = (await api.get(API + "/status")).json()
        assert after["source_url"] == PUBLIC and after["last_error"] and after["total"] == 2
    assert (await api.delete(url + "/override")).status_code == 204
    assert (await api.get(url)).json() == entry
    await _import(api, [{"model": "A-1", "title": "Custom item"}])
    assert (await api.post(API + "/refresh", json={"url": ""})).status_code == 200
    assert (await api.get(url)).json()["source"] == "custom"
    assert (await api.delete(url)).status_code == 204
    assert (await api.get(url)).json() == entry
    assert (await service.state()).events[0].kind == "catalog.updated"


async def test_optional_periodic_sync(api: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    called = asyncio.Event()

    async def download(url: str, etag: str | None) -> tuple[bytes | None, str | None]:
        called.set()
        return json.dumps(_v1()).encode(), None

    monkeypatch.setattr(network, "fetch_json", download)
    assert (await api.put(API + "/settings", json={"auto_update_hours": 169})).status_code == 422
    assert not called.is_set()
    await api.put(API + "/settings", json={"auto_update_hours": 24})
    await asyncio.wait_for(called.wait(), timeout=3)
    async with asyncio.timeout(3):
        while not (await api.get(API + "/status")).json()["total"]:
            await asyncio.sleep(0.01)
    assert (await api.put(API + "/settings", json={"auto_update_hours": 0})).json()[
        "auto_update_hours"
    ] == 0


async def test_audio_id_title_uses_catalog_without_rewriting_records(
    api: AsyncClient, service: Service
) -> None:
    uploaded = (await api.post("/api/media", files={"file": ("sample.wav", _wave())})).json()
    key, audio = uploaded["id"], uploaded["audio_id"]
    path = "/api/media/" + key
    assert (await api.patch(path, json={"title": str(audio)})).status_code == 200

    async def visible() -> str:
        return str((await api.get("/api/state")).json()["media"][0]["title"])

    assert await visible() == str(audio)
    data = _v1()
    for entry in data:
        entry.update(audio_id=[audio])
    await _import(api, data)
    assert await visible() == str(audio)  # Two equally plausible matches.
    data[1].update(audio_id=[])
    await _import(api, data)
    assert await visible() == "Über den See (Bücher)"
    stored = await service.media(key)
    assert stored and stored.title == str(audio)
    for title in ("My title", str(audio + 1)):
        assert (await api.patch(path, json={"title": title})).status_code == 200
        assert await visible() == title


async def test_manual_links_and_hash_matching(api: AsyncClient, service: Service) -> None:
    media = (await api.post("/api/media", files={"file": ("sample.wav", _wave())})).json()
    key = media["id"]
    item = await service.media(key)
    assert item
    digest = hashlib.sha1(item.path.read_bytes()[4096:], usedforsecurity=False).hexdigest()
    data = _v1()
    for i, record in enumerate(data):
        record.update(audio_id=[str(media["audio_id"])], hash=[digest.upper() if i else "0" * 40])
    await _import(api, data)
    await api.put("/api/tags/" + TAG, json={"media_id": key, "name": "My name"})
    await api.put("/api/tags/" + TAG2, json={})

    async def links() -> dict[str, Any]:
        return dict((await api.get(API + "/links")).json())

    matches = await links()
    exact = matches["media"][key]
    assert exact["model"] == "A-1" and matches["tags"][TAG] == exact
    other = (await api.get(API + "?q=B-2")).json()["items"][0]
    override = {"figure_id": other["id"]}
    assert (await api.put(API + "/media/" + key, json=override)).status_code == 204
    assert (await links())["tags"][TAG] == other
    assert (
        await api.put(API + "/tags/" + TAG.upper(), json={"figure_id": exact["id"]})
    ).status_code == 204
    assert (await links())["tags"][TAG] == exact
    assert (await links())["explicit_tags"] == [TAG]
    assert (await links())["explicit_media"] == [key]
    tag = next(t for t in (await service.state()).tags if t.ruid == TAG)
    assert tag.name == "My name" and tag.media_id == key
    await api.put(API + "/tags/" + TAG, json={"figure_id": None})
    assert (await links())["tags"][TAG] == other
    await api.put(API + "/media/" + key, json={"figure_id": None})
    assert (await links())["tags"][TAG] == exact
    async with service._sessions.begin() as session:
        await figures.set_model(session, TAG2, "B-2")
    assert (await links())["tags"][TAG2] == other
    assert (await api.put(API + "/tags/fake", json=override)).status_code == 422
    assert (await api.put(API + "/tags/" + TAG, json={"figure_id": "a" * 32})).status_code == 404
    assert (await api.put(API + "/media/" + "d" * 64, json=override)).status_code == 404
    await api.put(API + "/media/" + key, json=override)
    await api.delete("/api/tags/" + TAG)
    await api.delete("/api/tags/" + TAG2)
    assert (await api.delete("/api/media/" + key)).status_code == 204
    cleared = await links()
    assert not cleared["explicit_tags"] and not cleared["explicit_media"]


async def test_observed_media_fallback_and_digest_retention(
    api: AsyncClient, service: Service
) -> None:
    await service.observe(TAG)
    await _import(
        api,
        [
            {"model": "a", "title": "Left", "audio_id": [21], "hash": ["f" * 40]},
            {"model": "b", "title": "Right", "audio_id": [21], "hash": ["a" * 40]},
            {"model": "c", "title": "New", "audio_id": [22 + 0x50000000], "hash": ["1" * 40]},
        ],
    )

    async def remember(value: int, sha: str | None = None) -> dict[str, Any]:
        async with service._sessions.begin() as session:
            await figures.observed(session, TAG, value, sha)
        return dict((await api.get(API + "/links")).json()["tags"])

    assert await remember(21) == {}
    assert (await remember(21, "A" * 40))[TAG]["title"] == "Right"
    assert (await remember(21))[TAG]["title"] == "Right"
    assert (await remember(22))[TAG]["title"] == "New"
    assert await remember(22, "f" * 40) == {}
    assert (await remember(21, "a" * 40))[TAG]["title"] == "Right"
    async with service._sessions.begin() as session:
        await figures.forget_observation(session, TAG)
    assert (await api.get(API + "/links")).json()["tags"] == {}


async def test_manual_cover_and_lazy_offline_cache(
    api: AsyncClient, service: Service, monkeypatch: pytest.MonkeyPatch
) -> None:
    urls = []

    async def fetch(url: str) -> bytes:
        urls.append(url)
        await asyncio.sleep(0.01)
        return b"local representation"

    monkeypatch.setattr(network, "fetch_cover", fetch)
    await _import(api, _v1())
    entry = (await api.get(API + "?q=B-2")).json()["items"][0]
    assert not entry["cover_url"]
    url = API + "/" + entry["id"]
    assert (await api.get(url + "/cover")).status_code == 404
    assert (await api.put(API + "/settings", json={"online_covers": True})).status_code == 200
    cover_url = (await api.get(url)).json()["cover_url"]
    assert cover_url.startswith(API + "/") and PIC not in cover_url
    assert not urls
    offline = cover_url + "&local_only=true"
    await api.put("/api/tags/" + TAG, json={})
    await api.put(API + "/tags/" + TAG, json={"figure_id": entry["id"]})
    assert (await api.get(offline)).status_code == 404
    assert (await api.get(API + "/links")).json()["cached_covers"] == []
    assert not urls
    replies = await asyncio.gather(*(api.get(cover_url) for _ in range(5)))
    assert (await api.get(offline)).content == b"local representation"
    assert (await api.get(API + "/links")).json()["cached_covers"] == [entry["id"]]
    assert all(r.content == b"local representation" for r in replies)
    assert urls == [PIC]
    await api.put(API + "/settings", json={"online_covers": False})
    await service.close()
    await service.start()
    assert (await api.get(url)).json()["cover_url"] == cover_url
    assert (await api.get(cover_url)).content == b"local representation"
    bad = await api.put(url + "/cover", files={"file": ("poster.jpg", b"not an image")})
    assert bad.status_code == 422
    edited = await api.put(url + "/cover", files={"file": ("poster.png", _png())})
    manual = edited.json()
    assert manual["cover_custom"] and manual["cover_url"] != cover_url
    image = await api.get(manual["cover_url"])
    assert image.headers["content-type"] == "image/jpeg"
    assert Image.open(io.BytesIO(image.content)).size == (64, 80)
    assert (await api.delete(url + "/cover")).json()["cover_url"] == cover_url
    assert urls == [PIC]
    await api.put(API + "/settings", json={"online_covers": True})
    async with service._db.begin() as conn:
        await conn.execute(store.cache.update().values(stamp=0))

    async def unavailable(url: str) -> bytes:
        urls.append(url)
        raise network.DownloadError("Offline")

    monkeypatch.setattr(network, "fetch_cover", unavailable)
    for _ in range(2):
        assert (await api.get(cover_url)).content == b"local representation"
    assert urls == [PIC, PIC]


@pytest.mark.parametrize(
    "value",
    [
        "https://127.0.0.1/x",
        "file:///tmp/list.json",
        "https://[::1]/catalog",
        "https://user:password@station.invalid/",
        "https://example.invalid:8443/path",
        "https://test.invalid/file?k=secret",
        "http://example.invalid/file",
        "https://example.local/figures",
    ],
)
async def test_ineligible_catalog_sources(api: AsyncClient, value: str) -> None:
    assert (await api.post(API + "/refresh", json={"url": value})).status_code == 422


def test_bad_picture_reference_can_be_ignored() -> None:
    raw = [{"title": "Local", "model": "X", "pic": "file:///local.jpg"}]
    assert not next(iter(parse(json.dumps(raw).encode()).values())).pic


async def test_language_group_and_imported_variants(api: AsyncClient, service: Service) -> None:
    media = (await api.post("/api/media", files={"file": ("sample.wav", _wave())})).json()
    key = media["id"]
    item = await service.media(key)
    assert item
    digest = hashlib.sha1(item.path.read_bytes()[4096:], usedforsecurity=False).hexdigest()
    variants = [
        {
            "model": "V",
            "title": "A",
            "language": "de-de",
            "audio_id": [media["audio_id"]],
            "hash": [digest],
        },
        {
            "model": "V",
            "title": "B",
            "language": "de-ch",
            "audio_id": [media["audio_id"]],
            "hash": ["f" * 40],
        },
        {
            "model": "W",
            "title": "C",
            "language": "en-gb",
            "audio_id": [media["audio_id"]],
            "hash": [digest],
        },
        {"model": "X", "title": "D", "language": "de"},
    ]
    await _import(api, variants)
    for code, total in [("de", 3), ("DE", 3), ("de-ch", 1), ("en", 1), ("en-us", 0)]:
        assert (await api.get(API, params={"language": code})).json()["total"] == total
    await api.put("/api/tags/" + TAG, json={"media_id": key})
    await service.observe(TAG2)
    async with service._sessions.begin() as session:
        await figures.set_model(session, TAG, "V")
        await figures.set_model(session, TAG2, "V")
        await figures.observed(session, TAG2, media["audio_id"])
    links = (await api.get(API + "/links")).json()
    assert links["media"] == {}  # A and C both match, only the model hint resolves the tag.
    assert links["tags"][TAG]["title"] == "A" and TAG2 not in links["tags"]
    async with service._sessions.begin() as session:
        await figures.observed(session, TAG2, media["audio_id"], "f" * 40)
    assert (await api.get(API + "/links")).json()["tags"][TAG2]["title"] == "B"
