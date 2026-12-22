from pathlib import Path

from grizzlycloud.tb2 import desired
from test_management import started


async def test_defaults_override_and_reset(tmp_path: Path) -> None:
    async with started(tmp_path) as (service, admin):
        for box in ["one", "two"]:
            await service.record("box.seen", box=box)
        cc = service.boxes.settings("one")
        assert await desired(service, "unknown") is None
        values = {"baby_mode": True, "lightring_brightness": 61}
        assert (await admin.put("/api/settings", json={"values": values})).status_code == 200
        assert service.boxes.settings("one") == cc
        first = await desired(service, "one")
        assert first and first["age_mode"] == "1+" and first["lightring_brightness"] == 61
        for bad in [{"baby_mode": 1}, {"lightring_brightness": -1}, {"lightring_brightness": 101}]:
            assert (await admin.patch("/api/boxes/one", json=bad)).status_code == 422
        patch = {
            "baby_mode": False,
            "lightring_brightness": 0,
            "speaker": 2,
            "headphones": 1,
            "reverse": True,
        }
        assert (await admin.patch("/api/boxes/one", json=patch)).status_code == 200
        changed = await desired(service, "one")
        assert changed and changed["max_volume"] == 75 and changed["max_headphone_volume"] == 50
        assert (
            changed["age_mode"] == "3+"
            and changed["lightring_brightness"] == 0
            and changed["skipping_direction"] == "left"
        )
    async with started(tmp_path) as (service, admin):
        first = await desired(service, "one")
        second = await desired(service, "two")
        assert first and first["age_mode"] == "3+" and second and second["age_mode"] == "1+"
        await admin.delete("/api/boxes/one/overrides")
        reset = await desired(service, "one")
        assert reset and reset["lightring_brightness"] == 61
        await admin.patch("/api/boxes/one", json={"enabled": False})
        assert await desired(service, "one") is None
