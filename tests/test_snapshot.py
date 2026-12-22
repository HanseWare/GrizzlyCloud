"""Operational recovery with synthetic local libraries only."""

import asyncio
import os
import sqlite3
import stat
import sys
from contextlib import closing
from pathlib import Path
from zipfile import ZipFile, ZipInfo

import pytest
from cryptography.exceptions import InvalidTag
from grizzlycloud import accounts, snapshot
from test_figures import _import, _v1
from test_management import RUID, TAG, photo, sample, setup, started

PASSWORD = "synthetic snapshot phrase"
DB = "library.sqlite3"


async def test_encrypted_recovery_and_exclusions(tmp_path: Path) -> None:
    data, target = tmp_path / "source", tmp_path / "recovery"
    archive = tmp_path / "test.bcs"
    async with started(data) as (service, client):
        key = await setup(client)
        image = {"file": ("cover.png", photo())}
        assert (await client.post(TAG + "/image", files=image)).status_code == 200
        assert (await client.put(f"/api/media/{key}/cover", files=image)).status_code == 200
        await service.record("box.seen", box="demo")
        await _import(client, _v1())
        await client.put("/api/settings", json={"values": {"reverse": True}})
        await client.put("/api/quick-assignment/flex", json={"ruid": RUID})
        await client.put("/api/quick-assignment/next", json={"media_id": key})
        await client.put("/api/system/rtnl/settings", json={"color": False})
        await client.put("/api/system/admin-access", json={"warn_access": True})
        await client.put(f"/api/media/{key}/progress", json={"position_ms": 0, "finished": True})
    users = tmp_path / "private.json"
    accounts.edit(users, "admin", "synthetic operator password")
    for path in (
        "integrations.json",
        "device.key",
        "client.der",
        "extra.token",
        "rtnl.log",
        "media/orphan.taf",
        "upstream.toml",
        "device-certs/key.pem",
    ):
        file = data / path
        file.parent.mkdir(exist_ok=True)
        file.write_bytes(b"SECRET_OMIT")
    with closing(sqlite3.connect(data / DB)) as db:
        db.execute("INSERT INTO public_certificates VALUES (?,?)", ("certificate", b"SECRET_OMIT"))
        db.execute("INSERT INTO browser_extensions VALUES (?,1,'{}',?)", ("addon", b"SECRET_OMIT"))
        db.commit()
    before = (data / DB).read_bytes()
    assert await asyncio.to_thread(snapshot.create, data, archive, PASSWORD, users) == 3
    assert (data / DB).read_bytes() == before
    sealed = archive.read_bytes()
    assert b"SQLite format" not in sealed and b"argon2id" not in sealed
    plain = tmp_path / "decrypted-fixture"
    await asyncio.to_thread(snapshot._decrypt, archive, plain, PASSWORD)
    assert b"SECRET_OMIT" not in plain.read_bytes()
    with pytest.raises(InvalidTag):
        await asyncio.to_thread(snapshot.restore, archive, PASSWORD + "x", target)
    assert not target.exists()
    damaged = tmp_path / "corrupt"
    damaged.write_bytes(sealed[:-1] + bytes([sealed[-1] ^ 1]))
    with pytest.raises(InvalidTag):
        await asyncio.to_thread(snapshot.restore, damaged, PASSWORD, target)
    assert not target.exists()
    assert await asyncio.to_thread(snapshot.restore, archive, PASSWORD) == 3
    assert await asyncio.to_thread(snapshot.restore, archive, PASSWORD, target) == 3
    assert accounts._load(target / "accounts.json") == accounts._load(users)
    assert not any(b"SECRET_OMIT" in f.read_bytes() for f in target.rglob("*") if f.is_file())
    assert (target / "media" / f"{key}.taf").read_bytes() == sample()
    assert not (target / "integrations.json").exists()
    with closing(sqlite3.connect(target / DB)) as db:
        assert db.execute("SELECT COUNT(*) FROM figures_entries").fetchone() == (2,)
    async with started(target) as (service, client):
        assert (await service.state()).tags[0].name == "Maya"
        assert (await client.get("/api/settings")).json()["values"]["reverse"]
        assert (await client.get("/api/progress")).json()[key]["finished"]
        assert (await client.get(TAG + "/image")).status_code == 200
        assert (await client.get(f"/api/media/{key}/cover")).status_code == 200
        assert (await client.get("/api/system/admin-access")).json()["settings"]["warn_access"]
        assert not service.monitor.human.settings.color
        rules = (await client.get("/api/quick-assignment")).json()
        assert rules["flex"] == RUID and rules["next_media"] is None
    with pytest.raises(ValueError):
        snapshot.restore(archive, PASSWORD, target)
    with pytest.raises(ValueError):
        snapshot.create(data, archive, PASSWORD)


async def test_missing_corrupt_and_linked_assets_fail_before_publish(tmp_path: Path) -> None:
    data = tmp_path / "source"
    archive = tmp_path / "snapshot"
    async with started(data) as (_, client):
        key = await setup(client)
    media = data / "media" / f"{key}.taf"
    media.write_bytes(b"changed")
    with pytest.raises(ValueError):
        await asyncio.to_thread(snapshot.create, data, archive, PASSWORD)
    media.unlink()
    with pytest.raises(FileNotFoundError):
        await asyncio.to_thread(snapshot.create, data, archive, PASSWORD)
    outside = tmp_path / "other"
    outside.write_bytes(sample())
    os.link(outside, media)
    with pytest.raises(ValueError):
        await asyncio.to_thread(snapshot.create, data, archive, PASSWORD)
    with pytest.raises(ValueError):
        snapshot.create(data, data / "copy", PASSWORD)
    with pytest.raises(ValueError):
        snapshot.create(data, data / ".." / "copy", PASSWORD)
    assert not archive.exists()


async def test_untrusted_members_are_never_extracted(tmp_path: Path) -> None:
    data = tmp_path / "source"
    async with started(data):
        pass
    for i, member in enumerate(
        ["../outside", "device.key", "C:/file", "other\\file", "logging.json"]
    ):
        payload = tmp_path / f"payload{i}"
        with ZipFile(payload, "x") as package:
            package.write(data / DB, DB)
            info = ZipInfo(member)
            if member == "logging.json":
                info.external_attr = (stat.S_IFLNK | 0o777) << 16
            package.writestr(info, "bad")
        (tmp_path / str(i)).mkdir()
        with pytest.raises(ValueError):
            await asyncio.to_thread(snapshot._unpack, payload, tmp_path / str(i) / "stage")
    assert not (tmp_path / "outside").exists()


def test_cli_round_trip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = tmp_path / "source"

    async def seed() -> None:
        async with started(data):
            pass

    asyncio.run(seed())
    archive, target = tmp_path / "test.bcs", tmp_path / "other"
    monkeypatch.setattr(snapshot.getpass, "getpass", lambda prompt: PASSWORD)
    for command in [("create", data, archive), ("verify", archive), ("restore", archive, target)]:
        monkeypatch.setattr(sys, "argv", ["snapshot", *map(str, command)])
        snapshot.main()
    assert (target / DB).is_file()
    assert not (target / "accounts.json").exists()


async def test_reject_sqlite_sidecars_and_unsafe_references(tmp_path: Path) -> None:
    data = tmp_path / "source"
    archive = tmp_path / "snapshot"
    async with started(data) as (_, client):
        await setup(client)
    sidecar = data / (DB + "-wal")
    sidecar.write_bytes(b"synthetic fixture")
    with pytest.raises(ValueError, match="SQLite"):
        await asyncio.to_thread(snapshot.create, data, archive, PASSWORD)
    sidecar.unlink()
    with closing(sqlite3.connect(data / DB)) as db:
        db.execute("UPDATE tags SET image_id='../external'")
        db.commit()
    with pytest.raises(ValueError, match="identifier"):
        await asyncio.to_thread(snapshot.create, data, archive, PASSWORD)
    assert not archive.exists()
