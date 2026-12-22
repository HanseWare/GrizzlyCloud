"""Read-only preflight for an offline CC3200 test, with redacted output."""

import argparse
import hashlib
import ipaddress
import itertools
import json
import os
import re
import sqlite3
import stat
import subprocess
from collections.abc import Sequence
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID
from grizzlycloud.boxes import ProfileChange
from grizzlycloud.taf import BLOCK, _pages, _parse_header
from grizzlycloud.uid import UID
from grizzlycloud.wire import BoxSettings

_CHECK_ERRORS = (
    OSError,
    ValueError,
    TypeError,
    LookupError,
    StopIteration,
    sqlite3.Error,
    subprocess.SubprocessError,
    x509.ExtensionNotFound,
    x509.DuplicateExtension,
    InvalidSignature,
    UnsupportedAlgorithm,
)


def _args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("data", "cert", "key", "trust"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--chain", type=Path, help="Additional server chain in PEM format")
    parser.add_argument("--ca", type=Path, help="Root trusted by the speaker, PEM or DER")
    parser.add_argument("--leaf", type=Path, help="Client leaf if --trust points at an issuer")
    parser.add_argument("--hostname", help="Optional server name to check against SANs, offline")
    for option in ("speaker", "headphones"):
        parser.add_argument("--" + option, type=int, choices=[25, 50, 75, 100], default=25)
    parser.add_argument("--led", type=int, choices=[0, 1, 2], default=0)
    parser.add_argument("--disable-skip", action="store_true")
    parser.add_argument("--reverse", action="store_true")
    return parser.parse_args(argv)


def _require(condition: bool) -> None:
    if not condition:
        raise ValueError("Check failed")


def _certs(path: Path, *, pem: bool = False) -> list[x509.Certificate]:
    data = path.read_bytes()
    if pem or data.lstrip().startswith(b"-----BEGIN"):
        return x509.load_pem_x509_certificates(data)
    return [x509.load_der_x509_certificate(data)]


def _current(cert: x509.Certificate) -> None:
    now = datetime.now(UTC)
    _require(cert.not_valid_before_utc <= now <= cert.not_valid_after_utc)


def _purpose(cert: x509.Certificate, purpose: x509.ObjectIdentifier) -> None:
    _current(cert)
    try:
        _require(not cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca)
    except x509.ExtensionNotFound:
        pass
    try:
        _require(purpose in cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value)
    except x509.ExtensionNotFound:
        pass


def _issuer(leaf: x509.Certificate, ca: x509.Certificate) -> None:
    _current(ca)
    _require(ca.extensions.get_extension_for_class(x509.BasicConstraints).value.ca)
    try:
        _require(ca.extensions.get_extension_for_class(x509.KeyUsage).value.key_cert_sign)
    except x509.ExtensionNotFound:
        pass
    leaf.verify_directly_issued_by(ca)


def _hostname(leaf: x509.Certificate, host: str) -> bool:
    names = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        host = host.lower().strip(".")
        for value in names.get_values_for_type(x509.DNSName):
            name = value.lower()
            if host == name or (
                name.startswith("*.")
                and host.endswith(name[1:])
                and host.count(".") == name.count(".")
            ):
                return True
        return False
    return address in names.get_values_for_type(x509.IPAddress)


def _server(args: argparse.Namespace) -> None:
    certs = _certs(args.cert, pem=True)
    if args.chain:
        certs.extend(_certs(args.chain, pem=True))
    leaf = certs[0]
    _purpose(leaf, ExtendedKeyUsageOID.SERVER_AUTH)
    if args.hostname:
        _require(_hostname(leaf, args.hostname))
    key = args.key.read_bytes()
    loader = (
        serialization.load_pem_private_key
        if key.lstrip().startswith(b"-----BEGIN")
        else serialization.load_der_private_key
    )
    material = loader(key, password=None)
    if not isinstance(material, rsa.RSAPrivateKey):
        raise TypeError("RSA server key expected")
    _require(material.public_key() == leaf.public_key())
    _require(material.key_size >= 2048)
    if args.ca:
        root = _certs(args.ca)[0]
        if certs[-1] != root:
            certs.append(root)
    _require(len(certs) >= 2)
    for child, parent in itertools.pairwise(certs):
        _issuer(child, parent)


def _client(args: argparse.Namespace) -> str:
    allowed = _certs(args.trust)
    leaf = _certs(args.leaf)[0] if args.leaf else allowed[0]
    _purpose(leaf, ExtendedKeyUsageOID.CLIENT_AUTH)
    _require(bool(args.leaf) or len(allowed) == 1)
    if leaf not in allowed:
        issuer = next(item for item in allowed if item.subject == leaf.issuer)
        _issuer(leaf, issuer)
    return "Box-" + leaf.fingerprint(hashes.SHA256()).hex()[:12]


def _private(path: Path) -> bool:
    """Check common broad grants without resolving principals or printing ACLs."""
    if os.name != "nt":
        return path.stat().st_mode & 0o077 == 0
    script = """
$ErrorActionPreference = 'Stop'
$acl = Get-Acl -LiteralPath $env:GRIZZLYCLOUD_DOCTOR_KEY
$rules = $acl.GetAccessRules($true, $true, [System.Security.Principal.SecurityIdentifier])
foreach ($rule in $rules) {
    if ($rule.AccessControlType -eq 'Allow' -and ($rule.FileSystemRights -band 1) -and
        $rule.IdentityReference.Value -in @('S-1-1-0','S-1-5-11','S-1-5-32-545','S-1-5-32-546')) {
        exit 1
    }
}
exit 0
"""
    result = subprocess.run(
        ["pwsh", "-NoProfile", "-NonInteractive", "-Command", script],
        env={**os.environ, "GRIZZLYCLOUD_DOCTOR_KEY": str(path.resolve())},
        capture_output=True,
        timeout=15,
        check=False,
    )
    return result.returncode == 0


def _permissions(args: argparse.Namespace) -> None:
    for key in ("cert", "key", "trust", "ca", "leaf", "chain"):
        path = getattr(args, key)
        if path:
            _require(path.is_file() and os.access(path, os.R_OK))
    _require(_private(args.key))
    _require(os.access(args.data, os.R_OK | os.W_OK))
    _require(os.access(args.data / "library.sqlite3", os.R_OK | os.W_OK))


def _verify_taf(path: Path, size: int, audio_id: int) -> None:
    info = path.lstat()
    _require(stat.S_ISREG(info.st_mode) and info.st_size == size)
    with path.open("rb") as stream:
        first = stream.read(BLOCK)
        header = _parse_header(first)
        _require(header.id == audio_id and header.length == size - BLOCK)
        checksum = hashlib.sha1(usedforsecurity=False)
        digest = hashlib.sha256(first)
        index = 0
        while data := stream.read(BLOCK):
            index = _pages(data, index)
            checksum.update(data)
            digest.update(data)
        _require(
            index >= 3 and checksum.digest() == header.digest and digest.hexdigest() == path.stem
        )


def _database(directory: Path) -> sqlite3.Connection:
    db = (directory / "library.sqlite3").absolute()
    for suffix in ("-wal", "-journal"):
        sidecar = db.with_name(db.name + suffix)
        _require(not sidecar.exists() or sidecar.stat().st_size == 0)
    # The application uses SQLite rollback journals. Never create an SHM file.
    connection = sqlite3.connect(db.as_uri() + "?mode=ro&immutable=1", uri=True, timeout=2)
    connection.execute("PRAGMA query_only=ON")
    connection.execute("PRAGMA trusted_schema=OFF")
    return connection


def _assignments(args: argparse.Namespace) -> tuple[int, int]:
    with closing(_database(args.data)) as db:
        _require(db.execute("PRAGMA quick_check").fetchall() == [("ok",)])
        rows = db.execute(
            "SELECT t.ruid,t.media_id,m.size,m.audio_id FROM tags t "
            "LEFT JOIN media m ON m.id=t.media_id WHERE t.media_id IS NOT NULL"
        ).fetchall()
    _require(bool(rows))
    checked: set[str] = set()
    for ruid, media_id, size, audio_id in rows:
        _require(UID.from_ruid(ruid).ruid == ruid)
        _require(re.fullmatch(r"[a-f0-9]{64}", media_id) is not None)
        if media_id not in checked:
            _verify_taf(args.data / "media" / f"{media_id}.taf", size, audio_id)
            checked.add(media_id)
    return len(rows), len(checked)


def _profile(args: argparse.Namespace, box: str) -> BoxSettings:
    defaults = BoxSettings(
        speaker=args.speaker // 25 - 1,
        headphones=args.headphones // 25 - 1,
        skip=not args.disable_skip,
        reverse=args.reverse,
        led=args.led,
    )
    with closing(_database(args.data)) as db:
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='box_profiles'"
        ).fetchone():
            return defaults
        row = db.execute("SELECT overrides FROM box_profiles WHERE id=?", (box,)).fetchone()
    if not row:
        return defaults
    change = ProfileChange.model_validate(json.loads(row[0]))
    _require(change.enabled is not False)
    if change.override_cloud is False:
        print(
            "NOTE  Upstream settings preferred when available. Values below are the local fallback."
        )
    include = {"speaker", "headphones", "skip", "reverse", "led"}
    if change.override_fields:
        include.update(("field2", "field6"))
    return BoxSettings(**(vars(defaults) | change.model_dump(exclude_unset=True, include=include)))


def main(argv: Sequence[str] | None = None) -> int:
    args = _args(argv)
    errors = 0
    box = ""
    for label, check in [
        ("File access and private key permissions", _permissions),
        ("Server RSA key, CA signatures, dates and optional SAN", _server),
        ("Client leaf, trust and dates", _client),
    ]:
        try:
            identifier = check(args)
            if isinstance(identifier, str):
                box = identifier
        except _CHECK_ERRORS:
            # Paths, certificate subjects and backend error text can contain identities.
            print(f"FAIL  {label}")
            errors += 1
        else:
            print(f"PASS  {label}")
    try:
        _require(bool(box))
        settings = _profile(args, box)
    except _CHECK_ERRORS:
        print("FAIL  Device identity, access or profile settings")
        errors += 1
    else:
        print(
            f"PASS  Speaker {(settings.speaker + 1) * 25}%, headphones {(settings.headphones + 1) * 25}%, "
            f"LED {settings.led}, skip {settings.skip}, reverse {settings.reverse}, "
            f"fields 2/6 {settings.field2}/{settings.field6}"
        )
    try:
        links, titles = _assignments(args)
    except _CHECK_ERRORS:
        print("FAIL  Read-only library, assignments or TAF integrity")
        errors += 1
    else:
        print(f"PASS  {links} assignments, {titles} validated TAF files")
    if not errors:
        print("UNTESTED  Device CertificateVerify signature and live mTLS negotiation")
    print("NO-GO" if errors else "GO (offline checks only)")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
