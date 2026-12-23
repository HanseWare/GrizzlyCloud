"""Normalize TeddyCloud-compatible catalogs, preserving variants and ambiguous IDs."""

import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from .media_radio import station

DEFAULT_URL = "https://raw.githubusercontent.com/toniebox-reverse-engineering/tonies-json/release/toniesV2.json"
MAX_IMPORT = 32 * 1024**2
MAX_ROWS = 20000
Key = Annotated[str, StringConstraints(pattern="^[0-9a-f]{32}$")]
Model = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=512)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=512)]
AudioId = Annotated[int, Field(ge=0, le=4294967295, strict=True)]
Language = Annotated[str, StringConstraints(strip_whitespace=True, max_length=32, to_lower=True)]
Category = Annotated[str, StringConstraints(strip_whitespace=True, max_length=128)]
Tracks = Annotated[list[Text], Field(max_length=1024)]
AudioIds = Annotated[list[AudioId], Field(max_length=4096)]
Digest = Annotated[str, StringConstraints(pattern="^[0-9a-f]{40}$")]
Picture = Annotated[str, StringConstraints(max_length=2048)]


def fold(value: str) -> str:
    return "".join(
        ch
        for ch in unicodedata.normalize("NFKD", value.casefold())
        if not unicodedata.combining(ch)
    )


def cover_key(url: str) -> str:
    """Version the cached representation separately from stable figure IDs."""
    return digest("white-matte-v1:" + url)


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class Fields(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: Model
    title: Title
    series: Text = ""
    episodes: Text = ""
    category: Category = ""
    language: Language = ""
    tracks: Tracks = Field(default_factory=list)
    audio_ids: AudioIds = Field(default_factory=list)


class Record(Fields):
    pic: Picture = ""
    hashes: list[Digest | None] = Field(default_factory=list, max_length=4096)

    @model_validator(mode="after")
    def check_fields(self) -> "Record":
        if self.pic:
            station(self.pic)
        if self.hashes and len(self.hashes) != len(self.audio_ids):
            raise ValueError("Invalid audio identifiers")
        return self


class Patch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Title | None = None
    series: Text | None = None
    episodes: Text | None = None
    language: Language | None = None
    category: Category | None = None
    tracks: Tracks | None = None
    audio_ids: AudioIds | None = None
    pic: Picture | None = None

    @model_validator(mode="after")
    def check_changes(self) -> "Patch":
        if self.pic:
            station(self.pic)
        if not self.model_dump(exclude_none=True):
            raise ValueError("No changes supplied")
        return self


class Figure(Fields):
    id: Key
    source: Literal["community", "custom"]
    custom: bool
    cover_custom: bool
    overridden: bool
    cover_url: str | None


class Status(BaseModel):
    total: int
    custom: int
    updated_at: str | None
    languages: list[str]
    categories: list[str]
    source_url: str
    online_covers: bool
    auto_update_hours: int
    last_error: str | None


class Results(BaseModel):
    total: int
    items: list[Figure]


class Links(BaseModel):
    tags: dict[str, Figure]
    media: dict[str, Figure]
    explicit_tags: list[str]
    explicit_media: list[str]
    cached_covers: list[Key] = Field(default_factory=list)


def _text(value: object) -> str:
    if value is None:
        return ""
    if not isinstance(value, str | int) or isinstance(value, bool):
        raise TypeError("Invalid catalog text field")
    return str(value).strip()


def _list(value: object) -> list[Any]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise TypeError("Expected a list")
    return value


def _record(model: str, item: dict[str, Any]) -> Record:
    series = _text(item.get("series"))
    episode = _text(item.get("episodes") or item.get("episode"))
    title = _text(item.get("title")) or " - ".join(filter(None, [series, episode])) or model
    pic = _text(item.get("pic") or item.get("image"))
    if pic:
        try:
            if len(pic) > 2048:
                raise ValueError
            station(pic)
        except ValueError:
            pic = ""  # Ignore legacy relative, insecure and non-web filenames.
    values = item.get("audio_id", item.get("audio_ids", []))
    hashes = item.get("hash", [])
    if "ids" in item:
        items = _list(item["ids"])
        if any(not isinstance(row, dict) for row in items):
            raise ValueError("Invalid audio identifier")
        values = [row.get("audio-id") for row in items]
        hashes = [row.get("hash") for row in items]
    if not isinstance(hashes, list):
        hashes = [hashes]
    ids: list[int] = []
    checksums: list[str | None] = []
    for i, raw in enumerate(values if isinstance(values, list) else [values]):
        value = _text(raw)
        if not value:
            continue
        if not re.fullmatch(r"[0-9]{1,10}", value):
            raise ValueError("Invalid audio ID")
        ids.append(int(value))
        checksum = _text(hashes[i]).lower() if i < len(hashes) else ""
        checksums.append(checksum or None)
    tracks = _list(item.get("track-desc", item.get("tracks")))
    return Record(
        model=model,
        title=title,
        series=series,
        episodes=episode,
        language=_text(item.get("language")),
        category=_text(item.get("category")),
        tracks=[_text(t) for t in tracks],
        pic=pic,
        audio_ids=ids,
        hashes=checksums,
    )


def parse(data: bytes, *, archive_pictures: dict[str, str] | None = None) -> dict[str, Record]:
    """Resolve local picture references by the same edition keys as the catalog."""
    try:
        return _decode(data, archive_pictures)
    except TypeError as error:
        raise ValueError("Invalid catalog field type") from error


def _decode(data: bytes, archive_pictures: dict[str, str] | None) -> dict[str, Record]:
    if not 0 < len(data) <= MAX_IMPORT:
        raise ValueError("Catalog size outside allowed range")
    try:
        raw = json.loads(data.decode("utf-8-sig"))
    except (UnicodeError, RecursionError, json.JSONDecodeError) as error:
        raise ValueError("Invalid JSON file") from error
    if isinstance(raw, dict):
        raw = raw.get("tonies", raw.get("items"))
    if archive_pictures is not None and raw == []:
        return {}
    rows: list[Record] = []
    references: list[str] = []
    for item in _list(raw):
        if not isinstance(item, dict):
            raise TypeError("Expected catalog objects")
        model = _text(item.get("model", item.get("article")))
        variants = _list(item.get("data")) if "article" in item else [item]
        if not variants:
            raise ValueError("Empty catalog variant")
        for entry in variants:
            if not isinstance(entry, dict):
                raise TypeError("Invalid catalog variant")
            if not model and _text(entry.get("series")).casefold() == "coming soon":
                continue  # Unnumbered stock placeholder in the public release.
            if not model or not any(k in entry for k in ("title", "series", "episode", "episodes")):
                raise ValueError("Expected a model and title or series")
            if len(rows) >= MAX_ROWS:
                raise ValueError("Too many catalog entries")
            if archive_pictures is not None:
                # The ZIP importer handles local images separately. Never persist URLs from it.
                references.append(_text(entry.get("pic") or entry.get("image")))
                entry = {**entry, "pic": "", "image": ""}
            rows.append(_record(model, entry))
    if not rows:
        raise ValueError("Empty catalog")
    counts = Counter(r.model.casefold() for r in rows)
    editions = Counter((r.model.casefold(), r.language, r.title.casefold()) for r in rows)
    parsed: dict[str, Record] = {}
    for i, row in enumerate(rows):
        # Distinguish variants independently of their order in the JSON file.
        name = row.model.casefold()
        identity = [name] if counts[name] == 1 else [name, row.language, row.title.casefold()]
        if editions[(name, row.language, row.title.casefold())] > 1:
            identity.append(digest(json.dumps(row.tracks)))
        key = digest(json.dumps(identity))[:32]
        if key in parsed and parsed[key] != row:
            raise ValueError("Ambiguous duplicate model and title")
        if archive_pictures is not None:
            if key in archive_pictures and archive_pictures[key] != references[i]:
                raise ValueError("Ambiguous duplicate figure picture")
            archive_pictures[key] = references[i]
        parsed[key] = row
    return parsed


@dataclass
class Listing:
    public: Figure
    query: str
    pic: str
    checksums: dict[int, set[str]]


class Index:
    def __init__(
        self,
        rows: list[tuple[str, str, dict[str, Any]]],
        patches: dict[str, dict[str, Any]],
        images: dict[str, str],
        cached: set[str],
        options: dict[str, Any],
    ):
        self.items: dict[str, Listing] = {}
        self.models: dict[str, list[str]] = defaultdict(list)
        self.audio: dict[int, list[str]] = defaultdict(list)
        self.revision = options["revision"]
        online = bool(options["online"])
        for key, source, data in rows:
            patch = patches.get(key, {})
            if "audio_ids" in patch:
                data = {**data, "hashes": []}
            value = Record.model_validate({**data, **patch})
            manual = images.get(key)
            remote = cover_key(value.pic) if value.pic else None
            cover = manual or (remote if online or remote in cached else None)
            figure = Figure(
                id=key,
                source="custom" if source == "custom" else "community",
                custom=bool(manual or patch or source == "custom"),
                cover_custom=bool(manual),
                overridden=bool(patch),
                cover_url=f"/api/catalog/{key}/cover?v={cover}" if cover else None,
                **value.model_dump(exclude={"pic", "hashes"}),
            )
            terms = [
                value.model,
                value.title,
                value.series,
                value.episodes,
                *map(str, value.audio_ids),
            ]
            checksums: dict[int, set[str]] = defaultdict(set)
            for audio_id, sha in zip(value.audio_ids, value.hashes, strict=False):
                if sha:
                    checksums[audio_id].add(sha)
            self.items[key] = Listing(figure, fold(" ".join(terms)), value.pic, checksums)
        for key, listing in self.items.items():
            self.models[listing.public.model.casefold()].append(key)
            for audio_id in set(listing.public.audio_ids):
                self.audio[audio_id].append(key)
        self.ordered = sorted(self.items.values(), key=lambda row: (row.query, row.public.id))
        self.status = Status(
            total=len(self.items),
            custom=sum(int(i.public.custom) for i in self.ordered),
            updated_at=options["updated_at"],
            source_url=options["url"],
            online_covers=online,
            auto_update_hours=options.get("hours", 0),
            last_error=options.get("last_error"),
            languages=sorted({i.public.language for i in self.ordered if i.public.language}),
            categories=sorted({i.public.category for i in self.ordered if i.public.category}),
        )

    def search(
        self, q: str, language: str, category: str, audio_id: int | None, offset: int, limit: int
    ) -> Results:
        terms = fold(q).split()
        code = language.casefold()
        found = [
            i.public
            for i in self.ordered
            if (
                (
                    not code
                    or i.public.language == code
                    or (len(code) == 2 and i.public.language.startswith(code + "-"))
                )
                and (not category or i.public.category.casefold() == category.casefold())
                and (audio_id is None or audio_id in i.public.audio_ids)
                and all(term in i.query for term in terms)
            )
        ]
        return Results(total=len(found), items=found[offset : offset + limit])

    def match(
        self, audio_id: int, checksum: str | None, variants: list[str] | None = None
    ) -> Figure | None:
        for value in (audio_id, audio_id + 0x50000000) if audio_id < 0x50000000 else (audio_id,):
            candidates = [
                self.items[k]
                for k in self.audio.get(value, [])
                if variants is None or k in variants
            ]
            if not candidates:
                continue
            exact = [
                i for i in candidates if checksum and checksum in i.checksums.get(value, set())
            ]
            eligible = exact or [
                i for i in candidates if not checksum or not i.checksums.get(value)
            ]
            own = [i for i in eligible if i.public.source == "custom"]
            selected = own or eligible
            return selected[0].public if len(selected) == 1 else None
        return None
