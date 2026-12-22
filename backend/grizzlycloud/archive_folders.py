"""Portable logical library paths. Folder labels never become filesystem paths."""

from collections import defaultdict, deque
from dataclasses import dataclass, field
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .folders import MAX_DEPTH, MAX_FOLDERS, _Assignment, _Folder, validate_name


class Directory(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str
    parent: int | None = Field(default=None, ge=0)


class Tree(BaseModel):
    """Parents precede children. Integer references belong to this manifest only."""

    model_config = ConfigDict(extra="forbid", strict=True)
    folders: list[Directory] = Field(default_factory=list, max_length=MAX_FOLDERS)
    placements: dict[str, int] = Field(default_factory=dict, max_length=20_000)

    def check(self, titles: set[str]) -> None:
        depths: list[int] = []
        seen: set[tuple[int | None, str]] = set()
        for row in self.folders:
            if row.parent is not None and not 0 <= row.parent < len(depths):
                raise ValueError("Invalid folder parent")
            row.name = validate_name(row.name)
            depth = depths[row.parent] + 1 if row.parent is not None else 1
            key = row.parent, row.name.casefold()
            if key in seen or depth > MAX_DEPTH:
                raise ValueError("Duplicate or too deeply nested folder")
            depths.append(depth)
            seen.add(key)
        for media_id, index in self.placements.items():
            if media_id not in titles or not 0 <= index < len(depths):
                raise ValueError("Invalid folder placement")


class LibraryPaths:
    """Collect just the parent labels of imported TeddyCloud library files."""

    def __init__(self) -> None:
        self.tree = Tree()
        self._indices: dict[tuple[int | None, str], int] = {}
        self._seen: set[str] = set()

    def add(self, media_id: str, parts: list[str], warnings: list[str]) -> None:
        if media_id in self._seen:
            warnings.append("Multiple library paths for one title, first location kept")
            return
        self._seen.add(media_id)
        try:
            if len(parts) > MAX_DEPTH:
                raise ValueError("Too many levels")
            labels = [validate_name(item) for item in parts]
        except ValueError:
            warnings.append("Unsupported folder name or depth, title imported without a folder")
            return
        parent: int | None = None
        for label in labels:
            key: tuple[int | None, str] = parent, label.casefold()
            if key not in self._indices:
                if len(self.tree.folders) >= MAX_FOLDERS:
                    raise ValueError("Too many folders")
                self._indices[key] = len(self.tree.folders)
                self.tree.folders.append(Directory(name=label, parent=parent))
            parent = self._indices[key]
        if parent is not None:
            self.tree.placements[media_id] = parent


async def export_tree(session: AsyncSession, titles: set[str]) -> Tree | None:
    children: dict[str | None, list[_Folder]] = defaultdict(list)
    for row in await session.scalars(select(_Folder).order_by(_Folder.name, _Folder.id)):
        children[row.parent_id].append(row)
    tree = Tree()
    indices: dict[str, int] = {}
    queue = deque(children.pop(None, []))
    while queue:
        row = queue.popleft()
        parent = indices[row.parent_id] if row.parent_id is not None else None
        indices[row.id] = len(tree.folders)
        tree.folders.append(Directory(name=row.name, parent=parent))
        queue.extend(children.pop(row.id, []))
    if children or len(indices) > MAX_FOLDERS:
        raise ValueError("Broken or oversized library tree")
    for item in await session.scalars(select(_Assignment)):
        if item.folder_id not in indices:
            raise ValueError("Unknown folder")
        tree.placements[item.media_id] = indices[item.folder_id]
    tree.check(titles)
    return tree if tree.folders else None


@dataclass
class Plan:
    folders: list[_Folder] = field(default_factory=list)
    placements: list[_Assignment] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)

    async def apply(self, session: AsyncSession) -> None:
        if self.folders:
            session.add_all(self.folders)
            await session.flush()
        session.add_all(self.placements)


async def plan_merge(session: AsyncSession, tree: Tree | None) -> Plan:
    plan = Plan()
    if not tree:
        return plan
    known = {
        (row.parent_id, row.name.casefold()): row.id
        for row in await session.scalars(select(_Folder))
    }
    ids: list[str] = []
    paths: list[str] = []
    for entry in tree.folders:
        prefix = "" if entry.parent is None else paths[entry.parent] + "/"
        paths.append(prefix + entry.name)
        parent = None if entry.parent is None else ids[entry.parent]
        key = parent, entry.name.casefold()
        if key not in known:
            if len(known) >= MAX_FOLDERS:
                raise ValueError("Too many folders")
            known[key] = uuid4().hex
            plan.folders.append(_Folder(id=known[key], parent_id=parent, name=entry.name))
        else:
            plan.conflicts.append(f"{paths[-1]}: existing folder kept")
        ids.append(known[key])
    placements = {row.media_id: row.folder_id for row in await session.scalars(select(_Assignment))}
    for media_id, index in tree.placements.items():
        target = ids[index]
        if media_id not in placements:
            plan.placements.append(_Assignment(media_id=media_id, folder_id=target))
        else:
            plan.conflicts.append(f"{media_id[:12]}: existing folder assignment kept")
    return plan
