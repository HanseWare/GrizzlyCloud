"""Local-only package registration and lifecycle."""

import json
from pathlib import Path

import pytest
from test_management import bundle, started

sample = {
    "Card/plugin.json": json.dumps(
        {"pluginName": "Card", "standalone": True, "teddyCloudSection": "tonies"}
    ).encode(),
    "Card/index.html": b"<h1>Local</h1>",
    "Card/assets/app.js": b"true",
}


async def test_lifecycle(tmp_path: Path) -> None:
    async with started(tmp_path) as (_, client):
        body = {"file": ("card.zip", bundle(sample))}
        preview = await client.post("/api/plugins", files=body)
        assert preview.status_code == 200 and preview.json()["standalone"]
        assert (await client.get("/api/plugins/get")).json() == []
        saved = await client.post("/api/plugins?preview=false", files=body)
        assert saved.json() == preview.json()
        assert (await client.post("/api/plugins?preview=false", files=body)).status_code == 409
        addr = "/api/plugins/" + saved.json()["id"]
        assert (await client.get(addr + "/bundle")).status_code == 404
        assert (await client.put(addr, json={"enabled": "true"})).status_code == 422
        assert (await client.put(addr, json={"enabled": True})).status_code == 204
    async with started(tmp_path) as (_, client):
        assert (await client.get("/api/plugins")).json()[0]["enabled"]
        reply = await client.get(addr + "/bundle")
        assert reply.headers["content-type"] == "application/json"
        assert reply.json()["assets"]["assets/app.js"].startswith("data:text/javascript;base64,")
        assert (await client.put(addr, json={"enabled": False})).status_code == 204
        assert (await client.get(addr + "/bundle")).status_code == 404
        assert (await client.delete(addr)).status_code == 204
        assert not (await client.get("/api/plugins")).json()


@pytest.mark.parametrize(
    "edits",
    [
        {"Card/plugin.json": b'{"pluginName":" "}'},
        {"Card/plugin.json": b'{"pluginName":"Hi","standalone":"1"}'},
        {"Card/index.html": b""},
        {"Card/INDEX.HTML": b"demo"},
        {"Card/../escape.html": b"demo"},
        {"Nested/plugin.json": b"{}"},
        {"Card/a.js": b"demo", "elsewhere/a.js": b"demo"},
    ],
)
async def test_invalid_packages(tmp_path: Path, edits: dict[str, bytes]) -> None:
    async with started(tmp_path) as (_, client):
        result = await client.post(
            "/api/plugins?preview=false", files={"file": ("bad.zip", bundle(sample | edits))}
        )
        assert result.status_code == 422
        assert (await client.get("/api/plugins")).json() == []
