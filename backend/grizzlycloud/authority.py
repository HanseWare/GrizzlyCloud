"""Create a private certificate authority and server certificate for modified speakers.

A speaker with custom firmware trusts the CA file copied to it. New installations can
create that CA here. Others can adopt the CA certificate, server certificate and server key
their speakers already trust. The CA key is not needed for that. The files stay in the data directory and are never replaced.
"""

import os
import secrets
import shutil
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

# A speaker may connect before its clock is set. Use the validity known to work on the CC3200.
_START = datetime(2015, 11, 3, 15, 23, 19, tzinfo=UTC)
_END = datetime(2040, 6, 24, 15, 23, 19, tzinfo=UTC)


class AuthorityError(RuntimeError):
    """The certificate folder is incomplete or inconsistent and needs the operator."""


class ImportRejected(ValueError):
    """Files offered for adoption are unusable. The message is a stable code."""


@dataclass(frozen=True)
class Authority:
    folder: Path

    @property
    def ca(self) -> Path:
        return self.folder / "ca.pem"

    @property
    def ca_der(self) -> Path:
        return self.folder / "ca.der"

    @property
    def ca_key(self) -> Path:
        return self.folder / "ca-key.pem"

    @property
    def cert(self) -> Path:
        return self.folder / "server.pem"

    @property
    def key(self) -> Path:
        return self.folder / "server-key.pem"

    @property
    def marker(self) -> Path:
        """Present only in an adopted set, which has no CA key."""
        return self.folder / "imported.txt"


def _certificate(
    label: str,
    key: rsa.RSAPrivateKey,
    issuer: x509.Name | None,
    signer: rsa.RSAPrivateKey,
    names: list[x509.GeneralName] | None = None,
) -> x509.Certificate:
    """Follow the extension set of certificates the CC3200 is known to accept."""
    name = x509.Name(
        [
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "GrizzlyCloud"),
            x509.NameAttribute(NameOID.COMMON_NAME, label),
        ]
    )
    builder = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(issuer or name)
        .public_key(key.public_key())
        .serial_number(secrets.randbelow(2**31 - 1) + 1)
        .not_valid_before(_START)
        .not_valid_after(_END)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
    )
    if issuer is None:
        builder = builder.add_extension(
            x509.BasicConstraints(ca=True, path_length=0), critical=names is not None
        )
    else:
        builder = builder.add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(signer.public_key()), critical=False
        )
    if names is not None:
        is_ca = issuer is None
        builder = builder.add_extension(
            x509.KeyUsage(
                digital_signature=not is_ca,
                content_commitment=False,
                key_encipherment=not is_ca,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=is_ca,
                crl_sign=is_ca,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        if not is_ca:
            builder = builder.add_extension(
                x509.BasicConstraints(ca=False, path_length=None), critical=True
            )
            builder = builder.add_extension(
                x509.ExtendedKeyUsage([x509.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False
            )
            builder = builder.add_extension(x509.SubjectAlternativeName(names), critical=False)
    return builder.sign(signer, hashes.SHA256())


def _write_key(path: Path, key: rsa.RSAPrivateKey) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as output:
        output.write(
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )


def _check(files: Authority) -> None:
    try:
        ca = x509.load_pem_x509_certificate(files.ca.read_bytes())
        cert = x509.load_pem_x509_certificate(files.cert.read_bytes())
        key = serialization.load_pem_private_key(files.key.read_bytes(), password=None)
        cert.verify_directly_issued_by(ca)
        valid = (
            files.ca_der.read_bytes() == ca.public_bytes(serialization.Encoding.DER)
            and key.public_key() == cert.public_key()
        )
        if not files.marker.is_file():
            ca_key = serialization.load_pem_private_key(files.ca_key.read_bytes(), password=None)
            valid = valid and ca_key.public_key() == ca.public_key()
    except (OSError, ValueError, TypeError, InvalidSignature):
        valid = False
    if not valid:
        raise AuthorityError(
            f"Incomplete or mismatched certificates in {files.folder}. Restore a backup. "
            "A new CA would have to be copied to every speaker again."
        )


def ensure(folder: Path, *, names: list[x509.GeneralName] | None = None) -> Authority:
    """Return the existing certificates, or create all files at once if there are none."""
    files = Authority(folder)
    if not folder.exists():
        folder.parent.mkdir(parents=True, exist_ok=True)
        # mkdtemp restricts access to the current user on POSIX systems.
        work = Path(tempfile.mkdtemp(prefix=".device-certs-", dir=folder.parent))
        try:
            staged = Authority(work)
            ca_key = rsa.generate_private_key(public_exponent=65537, key_size=4096)
            key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
            ca = _certificate("GrizzlyCloud Device CA", ca_key, None, ca_key, names)
            cert = _certificate("GrizzlyCloud Server", key, ca.subject, ca_key, names)
            staged.ca.write_bytes(ca.public_bytes(serialization.Encoding.PEM))
            staged.ca_der.write_bytes(ca.public_bytes(serialization.Encoding.DER))
            staged.cert.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
            _write_key(staged.ca_key, ca_key)
            _write_key(staged.key, key)
            work.rename(folder)
        finally:
            shutil.rmtree(work, ignore_errors=True)
    _check(files)
    return files


def _public(raw: bytes, code: str) -> x509.Certificate:
    try:
        if raw.lstrip().startswith(b"-----BEGIN CERTIFICATE-----"):
            (leaf,) = x509.load_pem_x509_certificates(raw)
        else:
            leaf = x509.load_der_x509_certificate(raw)
        leaf.public_key()
    except (ValueError, TypeError, UnsupportedAlgorithm):
        raise ImportRejected(code) from None
    return leaf


def adopt(folder: Path, *, ca: bytes, cert: bytes, key: bytes) -> Authority:
    """Store an existing CA certificate and server identity (PEM or DER). Never replaces files."""
    root = _public(ca, "import_ca_invalid")
    leaf = _public(cert, "import_certificate_invalid")
    try:
        if not root.extensions.get_extension_for_class(x509.BasicConstraints).value.ca:
            raise ImportRejected("import_ca_invalid")
    except (x509.ExtensionNotFound, x509.DuplicateExtension):
        raise ImportRejected("import_ca_invalid") from None
    try:
        # TeddyCloud stores DER in files named .pem, so the content decides.
        if key.lstrip().startswith(b"-----BEGIN"):
            secret = serialization.load_pem_private_key(key, password=None)
        else:
            secret = serialization.load_der_private_key(key, password=None)
    except (ValueError, TypeError, UnsupportedAlgorithm):
        raise ImportRejected("import_key_invalid") from None
    if not isinstance(secret, rsa.RSAPrivateKey):
        raise ImportRejected("import_key_invalid")
    if secret.public_key() != leaf.public_key():
        raise ImportRejected("import_key_mismatch")
    # Never install a CA signing key as a server identity, even when a leaf
    # uses that same key. Legacy server certificates can lack BasicConstraints.
    if secret.public_key() == root.public_key():
        raise ImportRejected("import_certificate_invalid")
    try:
        for extension in leaf.extensions:
            value = extension.value
            if (
                (isinstance(value, x509.BasicConstraints) and value.ca)
                or (isinstance(value, x509.KeyUsage) and value.key_cert_sign)
                or (
                    isinstance(value, x509.ExtendedKeyUsage)
                    and x509.ExtendedKeyUsageOID.SERVER_AUTH not in value
                    and x509.ExtendedKeyUsageOID.ANY_EXTENDED_KEY_USAGE not in value
                )
            ):
                raise ImportRejected("import_certificate_invalid")
    except (x509.DuplicateExtension, UnsupportedAlgorithm):
        raise ImportRejected("import_certificate_invalid") from None
    try:
        leaf.verify_directly_issued_by(root)
    except (ValueError, TypeError, InvalidSignature, UnsupportedAlgorithm):
        raise ImportRejected("import_ca_mismatch") from None
    now = datetime.now(UTC)
    if any(not c.not_valid_before_utc <= now <= c.not_valid_after_utc for c in (root, leaf)):
        raise ImportRejected("import_expired")
    if folder.exists() or folder.is_symlink():
        raise ImportRejected("import_exists")
    work = Path(tempfile.mkdtemp(prefix=".device-certs-", dir=folder.parent))
    try:
        staged = Authority(work)
        staged.ca.write_bytes(root.public_bytes(serialization.Encoding.PEM))
        staged.ca_der.write_bytes(root.public_bytes(serialization.Encoding.DER))
        staged.cert.write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
        _write_key(staged.key, secret)
        staged.marker.write_text(
            "Adopted certificates. The CA key is not stored here.\n", encoding="ascii"
        )
        _check(staged)
        work.rename(folder)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return Authority(folder)
