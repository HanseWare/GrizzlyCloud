from pathlib import Path

import httpx
import pytest
from grizzlycloud import accounts
from grizzlycloud.api import create_app
from grizzlycloud.service import Service


async def test_login_and_logout(tmp_path: Path):
    path = tmp_path / "accounts.json"
    password = "example long passphrase"
    accounts.edit(path, "demo", password)
    accounts.edit(path, "second", password)
    accounts.edit(path, "second", None)
    assert password not in path.read_text()
    with pytest.raises(ValueError):
        accounts.edit(path, "demo", None)
    service = Service(tmp_path)
    await service.start()
    try:
        app = create_app(service, path)
        async with httpx.AsyncClient(
            base_url="http://localhost", transport=httpx.ASGITransport(app=app)
        ) as client:
            assert (await client.get("/api/state")).status_code == 401
            assert (await client.get("/api/backup")).status_code == 401
            assert (await client.get("/docs")).headers["location"] == "/login"
            assert (
                "Anmelden"
                in (await client.get("/login", headers={"Accept-Language": "de-DE"})).text
            )
            login = "/api/auth/login"
            data = {"username": "demo", "password": password}
            assert (
                await client.post(login, data=data, headers={"Origin": "http://elsewhere.test"})
            ).status_code == 403
            assert (
                await client.post(login, data={**data, "username": "unknown"})
            ).status_code == 401
            res = await client.post(login, data=data)
            assert res.status_code == 303 and "HttpOnly" in res.headers["set-cookie"]
            cookie = client.cookies[accounts.COOKIE]
            assert (await client.get("/api/state")).status_code == 200
            assert (await client.get("/api/auth/status")).json() == {
                "enabled": True,
                "user": "demo",
            }
            assert (await client.post("/api/auth/logout")).status_code == 204
            assert (
                await client.get("/api/state", headers={"Cookie": f"{accounts.COOKIE}={cookie}"})
            ).status_code == 401
            assert (await client.get("/api/auth/status")).json()["user"] is None
    finally:
        await service.close()


def test_explicit_missing_file_fails_closed(tmp_path: Path):
    with pytest.raises(FileNotFoundError):
        accounts.Access(tmp_path / "missing")


async def test_progress_per_account(tmp_path: Path):
    import io
    import wave

    path = tmp_path / "accounts.json"
    password = "example long passphrase"
    for name in ("first", "second"):
        accounts.edit(path, name, password)
    service = Service(tmp_path)
    await service.start()
    try:
        data = io.BytesIO()
        with wave.open(data, "wb") as track:
            track.setnchannels(1)
            track.setsampwidth(2)
            track.setframerate(48000)
            track.writeframes(bytes(96000))
        data.seek(0)
        item = await service.add_media(data, "Sample", ".wav")
        url = f"/api/media/{item.id}/progress"
        app = create_app(service, path)
        async with httpx.AsyncClient(
            base_url="http://localhost", transport=httpx.ASGITransport(app=app)
        ) as client:

            async def login(name: str):
                r = await client.post(
                    "/api/auth/login", data={"username": name, "password": password}
                )
                assert r.status_code == 303

            await login("first")
            assert (
                await client.put(url, json={"position_ms": 2000, "finished": False})
            ).status_code == 422
            assert (
                await client.put(url, json={"position_ms": 680, "finished": False})
            ).status_code == 200
            await login("second")
            assert (await client.get("/api/progress")).json() == {}
            assert (await client.put(url, json={"position_ms": 833, "finished": True})).json()[
                "position_ms"
            ] == 0
            await login("first")
            assert (await client.get("/api/progress")).json()[item.id]["position_ms"] == 680
            await client.put(url, json={"position_ms": 0, "finished": False})
            assert (await client.get("/api/progress")).json() == {}
            await client.delete(f"/api/media/{item.id}")
            await login("second")
            assert (await client.get("/api/progress")).json() == {}
    finally:
        await service.close()
