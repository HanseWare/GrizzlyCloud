"""Home Assistant entities and commands for the settings of each speaker."""

import asyncio
import io
import json
from functools import lru_cache
from typing import TYPE_CHECKING, Any

from fastapi import HTTPException
from PIL import Image

from . import figures, figures_store, media_catalog
from .boxes import BoxProfile, ProfileChange

if TYPE_CHECKING:
    from .service import Media, Service

# Keep the option order equal to the numeric value on the wire.
_VOLUME = ("25 %", "50 %", "75 %", "100 %")
_LED = ("on", "off", "dimmed")
_SELECTS = {
    "speaker": ("Speaker limit", "mdi:volume-high", _VOLUME),
    "headphones": ("Headphone limit", "mdi:headphones", _VOLUME),
    "led": ("Light", "mdi:led-on", _LED),
}
_SWITCHES = {
    "skip": ("Skip by tapping", "mdi:gesture-tap"),
    "reverse": ("Reverse tilt direction", "mdi:swap-horizontal"),
}
MAX_COMMAND = 16


def parse(field: str, payload: bytes) -> ProfileChange | None:
    """Accept only the published options. Everything else is ignored."""
    try:
        text = payload.decode("ascii")
    except UnicodeDecodeError:
        return None
    if field in _SELECTS and text in _SELECTS[field][2]:
        return ProfileChange.model_validate({field: _SELECTS[field][2].index(text)})
    if field in _SWITCHES and text in ("ON", "OFF"):
        return ProfileChange.model_validate({field: text == "ON"})
    return None


async def command(service: "Service", box: str, field: str, payload: bytes) -> bool:
    """Store a setting like the web interface does, so it survives a restart."""
    change = parse(field, payload)
    if change is None:
        return False
    # Look the speaker up by its ID at this moment. It may have been removed meanwhile.
    profile = next((p for p in await service.boxes.list(service) if p.id == box), None)
    if profile is None or not profile.override_cloud:
        return False
    (value,) = change.model_dump(exclude_unset=True).values()
    if getattr(profile, field) != value:
        await service.boxes.update(service, box, change)
    return True


def controls(box: BoxProfile, state: str, commands: str) -> dict[tuple[str, str], dict[str, Any]]:
    """Describe the entities as (component, field). Cloud settings cannot be changed here."""
    if not box.override_cloud:
        return {}
    result: dict[tuple[str, str], dict[str, Any]] = {}
    for field, (label, icon, options) in _SELECTS.items():
        result["select", field] = {
            "name": label,
            "icon": icon,
            "options": list(options),
            "value_template": "{{ " + json.dumps(options) + "[value_json." + field + "] }}",
        }
    for field, (label, icon) in _SWITCHES.items():
        result["switch", field] = {
            "name": label,
            "icon": icon,
            "value_template": "{{ 'ON' if value_json." + field + " else 'OFF' }}",
        }
    for (_, field), entity in result.items():
        entity |= {
            "state_topic": state,
            "command_topic": f"{commands}/{field}",
            "entity_category": "config",
        }
    return result


@lru_cache(maxsize=32)
def _small(data: bytes) -> bytes:
    with Image.open(io.BytesIO(data), formats=["JPEG"]) as image:
        image.thumbnail((480, 480))
        output = io.BytesIO()
        image.convert("RGB").save(output, "JPEG", quality=85)
        return output.getvalue()


async def _picture(service: "Service", ruid: str, media: "Media | None") -> bytes | None:
    """Prefer the tag's own picture, then its figure, then the cover of the title.

    Figure covers follow the download setting of the catalog.
    """
    from .service import _Tag

    async with service._sessions() as session:
        tag = await session.get(_Tag, ruid)
    if tag and tag.image_id:
        path = service.data_dir / "figures" / f"{tag.image_id}.jpg"
        return await asyncio.to_thread(path.read_bytes)
    index = await figures._index(service)
    linked = (await figures_store.assignments(service, index)).tags.get(ruid)
    if linked and (listing := index.items.get(linked.id)):
        try:
            return await figures._cover(service, listing, preload=True)
        except HTTPException:
            pass
    if media:
        details = await media_catalog.get(service, media)
        if details.cover_url:
            path = media_catalog.cover_path(service, media.id)
            return await asyncio.to_thread(path.read_bytes)
    return None


async def content(service: "Service", ruid: str | None) -> tuple[dict[str, Any], bytes]:
    """Title, length in seconds and picture of the tag on a speaker."""
    if not ruid:
        return {"title": None, "duration": None}, b""
    media = await service.resolve(ruid)
    title = media.title if media else None
    if media is None:
        links = await figures_store.assignments(service, await figures._index(service))
        if figure := links.tags.get(ruid):
            title = figure.title or " · ".join(filter(None, (figure.series, figure.episodes)))
    length = None
    if media and ruid not in await service.random_tags():
        try:
            length = round((await media_catalog.get(service, media)).duration_ms / 1000)
        except (OSError, ValueError):
            pass
    try:
        raw = await _picture(service, ruid, media)
        image = await asyncio.to_thread(_small, raw) if raw else b""
    except (OSError, ValueError, Image.DecompressionBombError):
        image = b""
    return {"title": title, "duration": length}, image
