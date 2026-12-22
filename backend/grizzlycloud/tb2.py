"""Toniebox 2 desired settings. Keep the CC3200 protobuf path independent."""

import time

from .service import Service


async def desired(service: Service, box: str) -> dict[str, object] | None:
    profile = next((p for p in await service.boxes.list(service) if p.id == box), None)
    if not profile or not profile.enabled or not service.boxes.allowed(box):
        return None
    # Deliberately leave alarms, schedules, timezone and analytics untouched.
    fields: dict[str, object] = {
        "age_mode": "1+" if profile.baby_mode else "3+",
        "max_volume": 25 * (profile.speaker + 1),
        "max_headphone_volume": 25 * (profile.headphones + 1),
        "skipping_enabled": profile.skip,
        "skipping_direction": "left" if profile.reverse else "right",
        "lightring_brightness": profile.lightring_brightness,
    }
    issued = time.time_ns() // 1_000_000
    return {**fields, "settings_applied": False, "settings_history": dict.fromkeys(fields, issued)}
