"""Migrate TeddyCloud personal catalog records and their ZIP-local artwork."""

import base64
import hashlib
import json
import re
from typing import Any
from urllib.parse import unquote, urlsplit
from zipfile import ZipFile, ZipInfo

from . import figures_catalog, media_catalog
from .zip_read import read_member


def _picture(files: dict[str, ZipInfo], root: str, reference: str) -> ZipInfo | None:
    """Resolve only a single filename inside the matching export's custom image tree."""
    if len(reference) > 2048 or reference.startswith("//") or not reference.isprintable():
        return None
    try:
        parts = urlsplit(reference)
        path = unquote(parts.path, errors="strict")
    except ValueError:
        return None
    if parts.scheme or parts.netloc or not path.isprintable():
        return None
    match = re.fullmatch(r"/?(?:data/)?(?:www/)?custom_img/([^/\\:]+)", path.casefold())
    if not match or not match[1].endswith((".png", ".jpg", ".jpeg", ".webp")):
        return None
    matches = [
        files[name]
        for folder in ("data/www/", "www/", "")
        if (name := root + folder + "custom_img/" + match[1]) in files
    ]
    if len(matches) > 1:
        raise ValueError("Ambiguous custom image path")
    return matches[0] if matches else None


def read_custom(
    archive: ZipFile, files: dict[str, ZipInfo], warnings: list[str], limit: int
) -> dict[str, Any]:
    """Stage normalized personal records for the existing transactional merge."""
    catalogs = [name for name in files if name.rsplit("/", 1)[-1] == "tonies.custom.json"]
    if not catalogs:
        return {}
    if len(catalogs) > 1:
        raise ValueError("Ambiguous personal catalogs")
    entry = files[catalogs[0]]
    if entry.file_size > figures_catalog.MAX_IMPORT:
        raise ValueError("Custom catalog too large")
    root = catalogs[0].removesuffix("tonies.custom.json")
    if root == "config/" or root.endswith("/config/"):
        root = root.removesuffix("config/")
    references: dict[str, str] = {}
    records = figures_catalog.parse(read_member(archive, entry), archive_pictures=references)
    if not records:
        return {}

    pictures: dict[str, dict[str, str]] = {}
    personal = {"records": {k: v.model_dump() for k, v in records.items()}, "images": pictures}
    remaining = limit - len(json.dumps(personal, ensure_ascii=False).encode())
    if remaining < 0:
        raise ValueError("Personal catalog exceeds archive limit")
    normalized: dict[str, dict[str, str] | None] = {}
    for key, reference in references.items():
        if not reference:
            continue
        source = _picture(files, root, reference)
        if source is None or source.file_size > media_catalog.MAX_COVER:
            warnings.append(f"{records[key].model}: local figure picture unavailable")
            continue
        # Decode a shared member only once, even when it is invalid.
        if source.filename not in normalized:
            try:
                image = media_catalog.normalize_image(read_member(archive, source), figure=True)
            except ValueError:
                normalized[source.filename] = None
            else:
                normalized[source.filename] = {
                    "digest": hashlib.sha256(image).hexdigest(),
                    "data": base64.b64encode(image).decode("ascii"),
                }
        picture = normalized[source.filename]
        if picture is None:
            warnings.append(f"{records[key].model}: invalid figure picture skipped")
            continue
        # Each reference occupies a separate record in the portable backup.
        remaining -= len(json.dumps({key: picture}))
        if remaining < 0:
            raise ValueError("Personal catalog exceeds archive limit")
        pictures[key] = picture
    return personal
