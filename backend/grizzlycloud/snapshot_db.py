"""Rebuild operational state using the installed schema and an explicit list of tables."""

import asyncio
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from . import box_models
from .media_catalog import Record
from .service import Service

DB = "library.sqlite3"
TABLES = (
    "media",
    "tags",
    "media_details",
    "media_jobs",
    "library_folders",
    "library_folder_assignments",
    "boxes",
    "box_profiles",
    "box_last_delivery",
    "box_private_tags",
    "plays",
    "events",
    "preferences",
    "encoding_settings",
    "progress",
    "notification_seen",
    "notification_overrides",
    "quick_assignment",
    "figures_automation",
    "figures_entries",
    "figures_links",
    "figures_images",
    "figures_cache",
    "figures_observed",
    "figures_patches",
    "figures_snapshots",
    "speaker_models",
    "speaker_model_links",
)


async def _schema(folder: Path) -> None:
    # Only the empty, private staging directory is initialized. Never start the source
    # or the restored instance, or open their integrations and device listeners.
    service = Service(folder)
    try:
        await service.start()
        async with service._db.begin() as conn:
            await conn.run_sync(box_models.schema.create_all)
    finally:
        await service.close()


def _hash(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{64}", value):
        raise ValueError("Invalid asset identifier")
    return value


def _assets(conn: sqlite3.Connection) -> dict[str, str]:
    media = {_hash(key) for (key,) in conn.execute("SELECT id FROM media")}
    result = {f"media/{key}.taf": key for key in media}
    for key, raw in conn.execute("SELECT id, data FROM media_details"):
        if key not in media:
            raise ValueError("Metadata without media")
        cover = Record.model_validate_json(raw).cover_sha256
        if cover:
            result[f"covers/{key}.jpg"] = cover
    for (image,) in conn.execute("SELECT DISTINCT image_id FROM tags WHERE image_id IS NOT NULL"):
        result[f"figures/{_hash(image)}.jpg"] = image
    return result


def project(source: Path, folder: Path) -> dict[str, str]:
    """Copy known columns into a clean database. Never import source SQL or freed pages."""
    if any(
        (source.parent / (source.name + suffix)).exists() for suffix in ("-wal", "-shm", "-journal")
    ):
        raise ValueError("Unclean SQLite state. Stop the service and check the database")
    asyncio.run(_schema(folder))
    with closing(sqlite3.connect((folder / DB).as_uri(), uri=True)) as conn:
        conn.execute("PRAGMA trusted_schema=OFF")
        conn.execute("PRAGMA secure_delete=ON")
        conn.execute("ATTACH DATABASE ? AS src", (source.as_uri() + "?mode=ro&immutable=1",))
        if conn.execute("PRAGMA src.integrity_check").fetchall() != [("ok",)]:
            raise ValueError("Source database integrity check failed")
        if (
            conn.execute("SELECT version_num FROM src.alembic_version").fetchall()
            != conn.execute("SELECT version_num FROM main.alembic_version").fetchall()
        ):
            raise ValueError("Use the matching GrizzlyCloud schema version")
        present = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM src.sqlite_master WHERE type='table' AND sql LIKE 'CREATE TABLE %'"
            )
        }
        if not {"media", "tags", "media_details"} <= present:
            raise ValueError("Missing library tables")
        with conn:
            for table in TABLES:
                if table not in present:
                    continue
                fields = [row[1] for row in conn.execute(f'PRAGMA main.table_info("{table}")')]
                original = {row[1] for row in conn.execute(f'PRAGMA src.table_info("{table}")')}
                if not fields or set(fields) != original:
                    raise ValueError("Incompatible operational data schema")
                columns = ", ".join(f'"{name}"' for name in fields)
                conn.execute(f'DELETE FROM main."{table}"')
                conn.execute(
                    f'INSERT INTO main."{table}" ({columns}) SELECT {columns} FROM src."{table}"'
                )
            # Preserve the reusable tag, never re-arm a time-limited assignment.
            conn.execute("UPDATE main.quick_assignment SET next_media=NULL, until=NULL")
            conn.execute("UPDATE main.figures_automation SET preload=0")
            if "figures_settings" in present:
                conn.execute("""UPDATE main.figures_settings SET
                  revision=(SELECT revision FROM src.figures_settings WHERE id=1),
                  updated_at=(SELECT updated_at FROM src.figures_settings WHERE id=1)
                  WHERE id=1 AND EXISTS(SELECT 1 FROM src.figures_settings WHERE id=1)""")
        conn.execute("DETACH DATABASE src")
        if conn.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Broken library links")
        if conn.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("Snapshot database integrity check failed")
        return _assets(conn)
