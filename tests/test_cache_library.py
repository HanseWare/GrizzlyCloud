"""Private cache promotion never changes existing tag assignments."""

import asyncio
from pathlib import Path

from grizzlycloud.device_cache import CacheRoute, schedule
from test_management import RUID, TAG, sample, started


async def test_manual_copy_validate_and_deduplicate(tmp_path: Path) -> None:
    async with started(tmp_path) as (service, client):
        folder = tmp_path / "upstream-cache"
        folder.mkdir(exist_ok=True)
        path = folder / ("1" * 64 + ".taf")
        path.write_bytes(sample())
        await client.put(TAG, json={"name": "Daytime"})
        lock = asyncio.Lock()
        service.boxes.cache[path.name] = CacheRoute("speaker", RUID, 100, lock)
        token = (await client.get("/api/cache")).json()["items"][0]["entry_id"]
        url = "/api/cache/" + token + "/library"
        async with lock:
            assert (await client.post(url)).status_code == 409
        response = await client.post(url)
        assert response.status_code == 200 and "path" not in response.json()
        assert (await client.post(url)).json() == response.json()
        state = await service.state()
        assert len(state.media) == 1 and state.tags[0].media_id is None
        path.write_bytes(b"not valid audio")
        assert (await client.post(url)).status_code == 404
        token = (await client.get("/api/cache")).json()["items"][0]["entry_id"]
        assert (await client.post("/api/cache/" + token + "/library")).status_code == 409
        assert (await client.delete("/api/cache")).status_code == 200
        assert (
            await client.get("/api/media/" + state.media[0].id + "/download")
        ).content == sample()


async def test_automatic_requires_opt_in_and_respects_lock(tmp_path: Path) -> None:
    async with started(tmp_path) as (service, client):
        assert not service.cache_to_library
        folder = tmp_path / "upstream-cache"
        folder.mkdir(exist_ok=True)
        path = folder / ("2" * 64 + ".taf")
        path.write_bytes(sample())
        lock = asyncio.Lock()
        schedule(service, path, lock)
        assert not service.cache_jobs
        reply = await client.put("/api/settings", json={"values": {"cache_to_library": True}})
        assert reply.status_code == 200
    async with started(tmp_path) as (service, client):
        assert service.cache_to_library
        async with lock:
            schedule(service, path, lock)
            assert service.cache_jobs and not (await service.state()).media
        await asyncio.gather(*service.cache_jobs)
        assert len((await service.state()).media) == 1
