"""Create, verify or restore an encrypted offline GrizzlyCloud operational snapshot."""

import argparse
import getpass
import hashlib
import json
import os
import shutil
import sqlite3
import stat
import tempfile
import warnings
from pathlib import Path
from typing import IO
from zipfile import ZIP_STORED, BadZipFile, ZipFile

from argon2 import extract_parameters
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from pydantic import BaseModel

from . import accounts
from .admin_access import Rules
from .human_log import LogSettings
from .snapshot_db import DB, project

MAGIC = b"GrizzlyCloud-Snapshot-1\n"
BLOCK = 1024 * 1024
LIMIT = 32 * 1024**3
MAX_FILES = 100_000
SETTINGS: dict[str, type[BaseModel]] = {"logging.json": LogSettings, "admin-access.json": Rules}
ACCOUNTS = "accounts.json"


def _path(raw: Path, *, new: bool = False) -> Path:
    path = raw.absolute()
    if os.name == "nt" and any(":" in part for part in path.parts[1:]):
        raise ValueError("Alternate streams are not supported")
    if ".." in path.parts or any(p.is_symlink() or p.is_junction() for p in (path, *path.parents)):
        raise ValueError("Links and parent traversal are not supported")
    if new and (path.exists() or not path.parent.is_dir()):
        raise ValueError("Choose a new destination in an existing directory")
    return path


def _file(raw: Path, limit: int = LIMIT) -> Path:
    path = _path(raw)
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
        raise ValueError("Expected an unlinked, regular file within the size limit")
    return path


def _key(password: str, salt: bytes) -> bytes:
    if len(password) < 15:
        raise ValueError("Use a passphrase of at least 15 characters")
    return Scrypt(salt=salt, length=32, n=2**17, r=8, p=1).derive(password.encode())


def _encrypt(plain: Path, output: Path, password: str) -> None:
    if plain.stat().st_size > LIMIT:
        raise ValueError("Snapshot exceeds 32 GiB")
    salt, nonce = os.urandom(16), os.urandom(12)
    header = MAGIC + salt + nonce
    cipher = Cipher(algorithms.AES(_key(password, salt)), modes.GCM(nonce)).encryptor()
    cipher.authenticate_additional_data(header)
    with plain.open("rb") as source, output.open("xb") as target:
        target.write(header)
        while chunk := source.read(BLOCK):
            target.write(cipher.update(chunk))
        target.write(cipher.finalize())
        target.write(cipher.tag)
        target.flush()
        os.fsync(target.fileno())


def _decrypt(archive: Path, plain: Path, password: str) -> None:
    with _file(archive, LIMIT + len(MAGIC) + 44).open("rb") as source:
        header = source.read(len(MAGIC) + 28)
        if not header.startswith(MAGIC) or len(header) != len(MAGIC) + 28:
            raise ValueError("Invalid snapshot header")
        size = os.fstat(source.fileno()).st_size - len(header) - 16
        if size <= 0:
            raise ValueError("Incomplete snapshot")
        cipher = Cipher(
            algorithms.AES(_key(password, header[-28:-12])), modes.GCM(header[-12:])
        ).decryptor()
        cipher.authenticate_additional_data(header)
        # No parsing or extraction until authentication succeeds.
        with plain.open("xb") as target:
            while size:
                chunk = source.read(min(BLOCK, size))
                if not chunk:
                    raise ValueError("Incomplete snapshot")
                target.write(cipher.update(chunk))
                size -= len(chunk)
            target.write(cipher.finalize_with_tag(source.read(16)))


def _copy(source: IO[bytes], target: IO[bytes], expected: str) -> None:
    digest = hashlib.sha256()
    while data := source.read(BLOCK):
        digest.update(data)
        target.write(data)
    if digest.hexdigest() != expected:
        raise ValueError("Referenced media or image checksum mismatch")


def _accounts(path: Path) -> bytes:
    users = accounts._load(_file(path, BLOCK))
    for encoded in users.values():
        extract_parameters(encoded)
    return json.dumps(users).encode()


def create(data: Path, archive: Path, password: str, users: Path | None = None) -> int:
    root = _path(data)
    output = _path(archive, new=True)
    if output.is_relative_to(root):
        raise ValueError("Keep the snapshot outside the data directory")
    source = _file(root / DB)
    before = source.stat()
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work = Path(tmp)
        stage = work / "projection"
        assets = project(source, stage)
        plain = work / "payload"
        total = (stage / DB).stat().st_size
        if total > LIMIT or len(assets) + 4 > MAX_FILES:
            raise ValueError("Too many files or oversized database")
        with ZipFile(plain, "x", ZIP_STORED) as package:
            package.write(stage / DB, DB)
            for name, model in SETTINGS.items():
                path = _path(root / name)
                if path.exists():
                    config = model.model_validate_json(_file(path, BLOCK).read_bytes())
                    package.writestr(name, config.model_dump_json())
            if users is not None:
                package.writestr(ACCOUNTS, _accounts(users))
            for name, digest in assets.items():
                path = _file(root / name)
                total += path.stat().st_size
                if total > LIMIT:
                    raise ValueError("Snapshot exceeds 32 GiB")
                with path.open("rb") as src, package.open(name, "w", force_zip64=True) as dest:
                    _copy(src, dest, digest)
        after = source.stat()
        if (before.st_ino, before.st_size, before.st_mtime_ns) != (
            after.st_ino,
            after.st_size,
            after.st_mtime_ns,
        ):
            raise ValueError("Database changed during snapshot")
        sealed = work / "sealed"
        _encrypt(plain, sealed, password)
        sealed.chmod(0o600)
        # Publishing a hard link is atomic and never replaces an existing archive.
        os.link(sealed, output)
        sealed.unlink()
        return len(assets)


def _unpack(plain: Path, stage: Path) -> int:
    with ZipFile(plain) as package:
        members = package.infolist()
        names = {info.filename for info in members}
        if (
            DB not in names
            or len(names) != len(members)
            or len(names) > MAX_FILES
            or sum(entry.file_size for entry in members) > LIMIT
        ):
            raise ValueError("Incomplete or oversized snapshot")
        for entry in members:
            if (
                entry.orig_filename != entry.filename
                or entry.is_dir()
                or entry.flag_bits & 1
                or entry.compress_type != ZIP_STORED
                or stat.S_IFMT(entry.external_attr >> 16) not in (0, stat.S_IFREG)
                or entry.external_attr & 0x400
                or (entry.filename in {*SETTINGS, ACCOUNTS} and entry.file_size > BLOCK)
            ):
                raise ValueError("Unsupported snapshot entry")
        db = stage.parent / "incoming.sqlite3"
        with package.open(DB) as src, db.open("xb") as target:
            shutil.copyfileobj(src, target, BLOCK)
        assets = project(db, stage)
        # Only names constructed from validated database digests can become paths.
        if names - {*SETTINGS, ACCOUNTS, DB} != set(assets):
            raise ValueError("Unreferenced or missing snapshot entries")
        for name, model in SETTINGS.items():
            if name in names:
                settings = model.model_validate_json(package.read(name))
                (stage / name).write_bytes(settings.model_dump_json().encode())
        if ACCOUNTS in names:
            path = stage / ACCOUNTS
            path.write_bytes(package.read(ACCOUNTS))
            path.chmod(0o600)
            path.write_bytes(_accounts(path))
        for name, digest in assets.items():
            with package.open(name) as src, (stage / name).open("xb") as dest:
                _copy(src, dest, digest)
        return len(assets)


def restore(archive: Path, password: str, destination: Path | None = None) -> int:
    """Omit the destination for a full verification without publishing restored files."""
    output = _path(destination, new=True) if destination is not None else None
    with tempfile.TemporaryDirectory(dir=output.parent if output else None) as tmp:
        work = Path(tmp)
        payload = work / "payload"
        _decrypt(archive, payload, password)
        stage = work / "library"
        count = _unpack(payload, stage)
        if output is not None:
            stage.chmod(0o700)
            stage.rename(_path(output, new=True))
        return count


def _prompt(message: str) -> str:
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        return getpass.getpass(message)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    backup = commands.add_parser("create", help="Back up a stopped library")
    backup.add_argument("data", type=Path)
    backup.add_argument("archive", type=Path)
    backup.add_argument("--accounts", type=Path, help="Include local administrator password hashes")
    check = commands.add_parser(
        "verify", help="Authenticate and verify in private temporary storage"
    )
    check.add_argument("archive", type=Path)
    load = commands.add_parser("restore", help="Restore into a new directory")
    load.add_argument("archive", type=Path)
    load.add_argument("destination", type=Path)
    args = parser.parse_args()
    try:
        password = _prompt("Snapshot passphrase: ")
        if args.action == "create":
            if password != _prompt("Confirm snapshot passphrase: "):
                parser.error("Passphrases differ")
            count = create(args.data, args.archive, password, args.accounts)
        else:
            count = restore(args.archive, password, getattr(args, "destination", None))
    except getpass.GetPassWarning:
        parser.error("Use a terminal with hidden input")
    except (InvalidTag, BadZipFile, ValueError, OSError, sqlite3.Error, EOFError):
        parser.error("Snapshot failed. Check passphrase, paths, free space and library integrity.")
    print(f"Snapshot {args.action} complete. Verified {count} referenced files.")


if __name__ == "__main__":
    main()
