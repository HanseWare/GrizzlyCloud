"""Offline preflight tests, using a local fixture CA and a synthetic database."""

import hashlib
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from grizzlycloud.taf import build_header

from lab.doctor import main


def _credential(
    directory: Path,
    label: str,
    parent: tuple[x509.Certificate, rsa.RSAPrivateKey] | None = None,
) -> tuple[x509.Certificate, rsa.RSAPrivateKey]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "private-" + label)])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .public_key(key.public_key())
        .issuer_name(parent[0].subject if parent else name)
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(hours=2))
        .not_valid_after(now + timedelta(days=2))
        .add_extension(x509.BasicConstraints(ca=parent is None, path_length=None), critical=True)
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("test.invalid")]), critical=False)
        .sign(parent[1] if parent else key, hashes.SHA256())
    )
    (directory / (label + ".pem")).write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    if label == "server":
        path = directory / "key"
        path.write_bytes(
            key.private_bytes(
                serialization.Encoding.DER,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
        path.chmod(0o600)
    return cert, key


@pytest.fixture
def prepared(tmp_path: Path) -> list[str]:
    ca = _credential(tmp_path, "ca")
    _credential(tmp_path, "server", ca)
    client, _ = _credential(tmp_path, "client", ca)
    (tmp_path / "device.der").write_bytes(client.public_bytes(serialization.Encoding.DER))
    box = "Box-" + client.fingerprint(hashes.SHA256()).hex()[:12]

    def page(data: bytes) -> bytes:
        return b"OggS" + bytes(22) + bytes([1, len(data)]) + data

    payload = page(b"OpusHead") + page(b"OpusTags") + page(b"sample")
    taf = (
        build_header(7, len(payload), hashlib.sha1(payload, usedforsecurity=False).digest())
        + payload
    )
    key = hashlib.sha256(taf).hexdigest()
    directory = tmp_path / "media"
    directory.mkdir()
    (directory / f"{key}.taf").write_bytes(taf)
    db = sqlite3.connect(tmp_path / "library.sqlite3")
    with db:
        db.execute("CREATE TABLE media (id TEXT, size INTEGER, audio_id INTEGER)")
        db.execute("CREATE TABLE tags (ruid TEXT, media_id TEXT)")
        db.execute("CREATE TABLE box_profiles (id TEXT, overrides TEXT)")
        db.execute("INSERT INTO media VALUES(?,?,?)", (key, len(taf), 7))
        db.execute("INSERT INTO tags VALUES(?,?)", ("563412abefbeadde", key))
        db.execute(
            "INSERT INTO box_profiles VALUES(?,?)", (box, '{"name":"Private room","speaker":1}')
        )
    db.close()
    return [
        "--data",
        str(tmp_path),
        "--cert",
        str(tmp_path / "server.pem"),
        "--key",
        str(tmp_path / "key"),
        "--chain",
        str(tmp_path / "ca.pem"),
        "--trust",
        str(tmp_path / "device.der"),
        "--hostname",
        "test.invalid",
    ]


def test_preflight_has_no_side_effects(
    tmp_path: Path,
    prepared: list[str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    def snapshot() -> dict[Path, tuple[int, bytes]]:
        return {
            p: (p.stat().st_mtime_ns, p.read_bytes()) for p in tmp_path.rglob("*") if p.is_file()
        }

    before = snapshot()
    assert main(prepared) == 0
    assert snapshot() == before
    report = capsys.readouterr().out
    assert "GO (offline checks only)" in report and "Speaker 50%" in report
    assert all(
        value not in report
        for value in ("Box-", "Private room", "563412abefbeadde", str(tmp_path), "test.invalid")
    )
    prepared[prepared.index("--trust") + 1] = str(tmp_path / "ca.pem")
    assert main(prepared + ["--leaf", str(tmp_path / "client.pem")]) == 0


def test_preflight_fails_closed(
    tmp_path: Path, prepared: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(prepared[:-1] + ["wrong.invalid"]) == 1
    db = sqlite3.connect(tmp_path / "library.sqlite3")
    with db:
        db.execute("UPDATE box_profiles SET overrides = ?", ('{"enabled":false}',))
    db.close()
    assert main(prepared) == 1
    (taf,) = (tmp_path / "media").iterdir()
    taf.write_bytes(taf.read_bytes()[:-1] + b"X")
    (tmp_path / "key").write_bytes(b"PRIVATE DATA")
    assert main(prepared) == 1
    report = capsys.readouterr().out
    assert "NO-GO" in report and "FAIL  Read-only library" in report
    assert "PRIVATE DATA" not in report and str(tmp_path) not in report


def test_preflight_never_creates_database(tmp_path: Path, prepared: list[str]) -> None:
    folder = tmp_path / "empty"
    folder.mkdir()
    prepared[1] = str(folder)
    assert main(prepared) == 1
    assert not list(folder.iterdir())
