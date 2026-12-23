"""Play one random title of the playlist assigned to a tag, picked anew for each download."""

import random
import re

from . import media_catalog
from .service import Media, Service


async def _titles(service: Service, playlist: Media) -> list[Media]:
    try:
        details = await media_catalog.get(service, playlist)
    except (OSError, ValueError):
        return []
    if details.kind not in {"playlist", "audiobook"}:
        return []
    found = []
    for key in dict.fromkeys(entry.media_id for entry in details.chapters):
        if key and (item := await service.media(key)):
            found.append(item)
    return found


async def pick(
    service: Service, box: str, ruid: str, playlist: Media, region: str, if_range: str
) -> tuple[Media, bool]:
    """Return the title and whether the requested byte range belongs to it.

    A speaker resumes an interrupted download with a range. It has to receive the rest
    of the same title. Without a reliable match it gets another title from the start.
    """
    titles = await _titles(service, playlist)
    if len(titles) < 2:
        # Too few source titles are left. Play the complete playlist instead.
        return playlist, True
    last = service.picks.get((box, ruid))
    if region and not re.fullmatch(r"bytes=0*-", region):
        for item in titles:
            if item.id == last and if_range in ("", str(item.audio_id)):
                return item, True
        # The last choice is lost after a restart. An unambiguous audio ID is sufficient.
        matching = [item for item in titles if if_range == str(item.audio_id)]
        if last is None and len(matching) == 1:
            service.picks[box, ruid] = matching[0].id
            return matching[0], True
    choice = random.choice([item for item in titles if item.id != last])
    service.picks[box, ruid] = choice.id
    return choice, False
