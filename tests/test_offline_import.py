"""A single-use certificate import never starts a service or accepts CA signing keys."""

import sys
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from grizzlycloud import __main__ as cli
from grizzlycloud import authority


async def test_offline_import(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    old = authority.ensure(tmp_path / "old")
    dest = tmp_path / "new"
    key = serialization.load_pem_private_key(old.key.read_bytes(), password=None)
    mislabeled = tmp_path / "key.pem"
    mislabeled.write_bytes(
        key.private_bytes(
            serialization.Encoding.DER,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        )
    )
    command = [
        "grizzlycloud",
        "--container",
        "--data",
        str(dest),
        "--import-device-ca",
        str(old.ca_der),
        "--import-device-cert",
        str(old.cert),
        "--import-device-key",
        str(mislabeled),
    ]
    for invalid in [
        command[:-2],
        [*command, "--create-certificates"],
        [*command, "--device-host", "127.0.0.1"],
    ]:
        monkeypatch.setattr(sys, "argv", invalid)
        with pytest.raises(SystemExit):
            cli.arguments()
    monkeypatch.setattr(sys, "argv", command)
    await cli.run(cli.arguments())
    files = authority.Authority(dest / "device-certs")
    assert list(dest.iterdir()) == [files.folder]
    assert files.marker.is_file() and not files.ca_key.exists()
    assert files.ca_der.read_bytes() == old.ca_der.read_bytes()
    assert files.cert.read_bytes() == old.cert.read_bytes()
    assert files.key.read_bytes() == old.key.read_bytes()
    with pytest.raises(SystemExit, match="import_exists"):
        await cli.run(cli.arguments())


def test_ca_credentials_cannot_be_adopted_as_server(tmp_path: Path) -> None:
    old = authority.ensure(tmp_path / "old")
    ca = x509.load_pem_x509_certificate(old.ca.read_bytes())
    signing_key = serialization.load_pem_private_key(old.ca_key.read_bytes(), None)
    assert isinstance(signing_key, rsa.RSAPrivateKey)
    target = tmp_path / "adopt"
    for same_key in (True, False):
        key = (
            signing_key
            if same_key
            else rsa.generate_private_key(public_exponent=65537, key_size=2048)
        )
        invalid = (
            x509.CertificateBuilder()
            .serial_number(17)
            .subject_name(x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "test.invalid")]))
            .issuer_name(ca.subject)
            .not_valid_before(ca.not_valid_before_utc)
            .not_valid_after(ca.not_valid_after_utc)
            .public_key(key.public_key())
            .add_extension(x509.BasicConstraints(ca=not same_key, path_length=None), critical=True)
            .sign(signing_key, hashes.SHA256())
        )
        with pytest.raises(authority.ImportRejected, match="import_certificate_invalid"):
            authority.adopt(
                target,
                ca=old.ca_der.read_bytes(),
                cert=invalid.public_bytes(serialization.Encoding.DER),
                key=key.private_bytes(
                    serialization.Encoding.PEM,
                    serialization.PrivateFormat.PKCS8,
                    serialization.NoEncryption(),
                ),
            )
        assert not target.exists()
