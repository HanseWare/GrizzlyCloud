"""Offline public certificate inventory for the loopback administration app."""

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal
from weakref import WeakKeyDictionary

from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from fastapi import APIRouter, FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from starlette.datastructures import UploadFile

from .service import Service

_MAX = 65536
_LIMIT = 128
_NOSTORE = {"Cache-Control": "no-store"}
_PEM = re.compile(rb"-----BEGIN CERTIFICATE-----\s+[a-zA-Z0-9+/=\r\n]+-----END CERTIFICATE-----")
_INVALID = (
    ValueError,
    TypeError,
    UnsupportedAlgorithm,
    x509.DuplicateExtension,
    x509.UnsupportedGeneralNameType,
)


class _Base(DeclarativeBase):
    pass


class _Public(_Base):
    __tablename__ = "public_certificates"
    fingerprint: Mapped[str] = mapped_column(primary_key=True)
    der: Mapped[bytes]


class _Staged(_Base):
    """Inactive inventory references only. Never read by device startup or TLS."""

    __tablename__ = "public_certificate_sets"
    generation: Mapped[str] = mapped_column(primary_key=True)
    ca: Mapped[str | None]
    server: Mapped[str | None]


async def setup(service: Service) -> None:
    async with service._db.begin() as connection:
        await connection.run_sync(_Base.metadata.create_all)


@dataclass
class _Snapshot:
    configured: list[tuple[str, x509.Certificate]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    key_check: str = "absent"


_snapshots: WeakKeyDictionary[Service, _Snapshot] = WeakKeyDictionary()


def _sha(cert: x509.Certificate) -> str:
    return cert.fingerprint(hashes.SHA256()).hex()


def _ca(cert: x509.Certificate) -> bool:
    try:
        return cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
    except x509.ExtensionNotFound:
        return False


def _client(cert: x509.Certificate) -> bool:
    if _ca(cert):
        return False
    try:
        usage = cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
        if x509.ExtendedKeyUsageOID.CLIENT_AUTH not in usage:
            return False
    except x509.ExtensionNotFound:
        pass
    try:
        return cert.extensions.get_extension_for_class(x509.KeyUsage).value.digital_signature
    except x509.ExtensionNotFound:
        return True


def _read(raw: bytes) -> x509.Certificate:
    """Parse exactly one public certificate. Reject bundles and trailing data."""
    if not 0 < len(raw) <= _MAX:
        raise ValueError
    if _PEM.fullmatch(raw.strip()):
        leaf = x509.load_pem_x509_certificate(raw.strip())
    else:
        leaf = x509.load_der_x509_certificate(raw)
        if leaf.public_bytes(serialization.Encoding.DER) != raw:
            raise ValueError
    _client(leaf)
    leaf.public_key()
    return leaf


def configure(
    service: Service,
    *,
    cert: Path | None = None,
    chain: Path | None = None,
    key: Path | None = None,
    trust: Path | None = None,
    client: Path | None = None,
) -> None:
    """Snapshot startup inputs. Neither paths nor private keys are retained."""
    # Update in place. The admin routes keep a reference to this object.
    state = _snapshots.setdefault(service, _Snapshot())
    state.configured, state.errors, state.key_check = [], [], "absent"
    for role, path in (("server", cert), ("chain", chain), ("trust", trust), ("client", client)):
        if not path:
            continue
        try:
            raw = path.read_bytes()
            leaves = (
                x509.load_pem_x509_certificates(raw)
                if b"-----BEGIN CERTIFICATE-----" in raw
                else [_read(raw)]
            )
            for index, leaf in enumerate(leaves):
                _client(leaf)
                leaf.public_key()
                state.configured.append(("chain" if role == "server" and index else role, leaf))
        except (OSError, *_INVALID):
            state.errors.append(role)
    if key:
        state.key_check = "unreadable"
        try:
            raw = key.read_bytes()
            loader = (
                serialization.load_pem_private_key
                if raw.lstrip().startswith(b"-----BEGIN")
                else serialization.load_der_private_key
            )
            private = loader(raw, password=None)
            server = next((leaf for role, leaf in state.configured if role == "server"), None)
            if server:
                state.key_check = (
                    "match" if private.public_key() == server.public_key() else "mismatch"
                )
        except (OSError, *_INVALID):
            pass


class Certificate(BaseModel):
    role: str
    fingerprint: str
    valid_from: datetime
    valid_to: datetime
    status: str
    algorithm: str
    ca: bool
    may_provision: bool
    trust_relation: str
    server_candidate: bool
    ca_candidate: bool


Fingerprint = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Generation = Literal["tb1", "tb2"]


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ca: Fingerprint | None
    server: Fingerprint | None


class Staged(Selection):
    relation: Literal["incomplete", "direct", "unknown"] = "incomplete"


class Inventory(BaseModel):
    listening: bool
    configured: list[Certificate]
    imported: list[Certificate]
    staged: dict[str, Staged]
    errors: list[str]
    key_check: str


class _Profile(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    name: str = Field(min_length=1, max_length=80)


def _relation(cert: x509.Certificate, state: _Snapshot) -> str:
    for role, issuer in state.configured:
        if role != "trust":
            continue
        if cert == issuer:
            return "pinned"
        if _ca(issuer):
            try:
                cert.verify_directly_issued_by(issuer)
                return "direct"
            except (*_INVALID, InvalidSignature):
                pass
    return "unknown"


def _server_candidate(leaf: x509.Certificate) -> bool:
    if _ca(leaf):
        return False
    try:
        usage = leaf.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
        if x509.ExtendedKeyUsageOID.SERVER_AUTH not in usage:
            return False
    except x509.ExtensionNotFound:
        pass
    try:
        key_usage = leaf.extensions.get_extension_for_class(x509.KeyUsage).value
        return key_usage.digital_signature or key_usage.key_encipherment or key_usage.key_agreement
    except x509.ExtensionNotFound:
        return True


def _ca_candidate(leaf: x509.Certificate) -> bool:
    if not _ca(leaf):
        return False
    try:
        return leaf.extensions.get_extension_for_class(x509.KeyUsage).value.key_cert_sign
    except x509.ExtensionNotFound:
        return True


def _staged(ca: str | None, server: str | None, imported: dict[str, x509.Certificate]) -> Staged:
    result = Staged(ca=ca, server=server)
    if ca and server:
        try:
            imported[server].verify_directly_issued_by(imported[ca])
            result.relation = "direct"
        except (*_INVALID, InvalidSignature, KeyError):
            result.relation = "unknown"
    return result


def _describe(role: str, leaf: x509.Certificate, state: _Snapshot) -> Certificate:
    now = datetime.now(UTC)
    start, end = leaf.not_valid_before_utc, leaf.not_valid_after_utc
    status = "valid"
    if now < start:
        status = "future"
    elif now > end:
        status = "expired"
    elif end <= now + timedelta(days=30):
        status = "soon"
    is_client = _client(leaf) and not any(
        kind in ("server", "chain") and leaf == item for kind, item in state.configured
    )
    key = leaf.public_key()
    return Certificate(
        role=role,
        fingerprint=_sha(leaf),
        valid_from=start,
        valid_to=end,
        status=status,
        algorithm=f"{leaf.public_key_algorithm_oid.dotted_string}"
        if not hasattr(key, "key_size")
        else f"{type(key).__name__.replace('PublicKey', '').strip('_')} {key.key_size}",
        ca=_ca(leaf),
        ca_candidate=_ca_candidate(leaf),
        server_candidate=_server_candidate(leaf),
        may_provision=is_client and start <= now <= end,
        trust_relation=_relation(leaf, state) if is_client else "none",
    )


async def _upload(request: Request) -> x509.Certificate:
    if request.headers.get("content-type") != "application/octet-stream":
        raise HTTPException(415, "Expected raw public certificate")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > _MAX:
            raise HTTPException(413, "Certificate too large")
        data.extend(chunk)
    try:
        return _read(bytes(data))
    except _INVALID:
        raise HTTPException(422, "Select a single public certificate") from None


async def _store_public(service: Service, leaves: list[x509.Certificate]) -> None:
    async with service._write, service._sessions.begin() as session:
        existing = set(await session.scalars(select(_Public.fingerprint)))
        unique = {_sha(leaf): leaf for leaf in leaves}
        if len(existing.union(unique)) > _LIMIT:
            raise HTTPException(409, "Public inventory full")
        for key, leaf in unique.items():
            if key not in existing:
                session.add(
                    _Public(fingerprint=key, der=leaf.public_bytes(serialization.Encoding.DER))
                )


def install(app: FastAPI, service: Service) -> None:
    router = APIRouter(prefix="/api/certificates", tags=["Certificates"])
    state = _snapshots.setdefault(service, _Snapshot())

    async def lookup(fingerprint: str) -> x509.Certificate:
        for _, leaf in state.configured:
            if _sha(leaf) == fingerprint:
                return leaf
        async with service._sessions() as session:
            row = await session.get(_Public, fingerprint)
            if row:
                leaf = _read(row.der)
                if _sha(leaf) == fingerprint:
                    return leaf
        raise HTTPException(404)

    @router.get("")
    async def inventory(response: Response) -> Inventory:
        response.headers.update(_NOSTORE)
        async with service._sessions() as session:
            rows = await session.scalars(select(_Public).order_by(_Public.fingerprint))
            imported = {row.fingerprint: _read(row.der) for row in rows}
            selections = await session.scalars(select(_Staged))
            staged = {row.generation: _staged(row.ca, row.server, imported) for row in selections}
            return Inventory(
                listening=service.boxes.diagnostics.listening,
                configured=[_describe(role, leaf, state) for role, leaf in state.configured],
                imported=[_describe("imported", leaf, state) for leaf in imported.values()],
                staged=staged,
                errors=state.errors,
                key_check=state.key_check,
            )

    @router.post("/inspect")
    async def inspect(request: Request, response: Response) -> Certificate:
        response.headers.update(_NOSTORE)
        return _describe("preview", await _upload(request), state)

    @router.post("/import")
    async def save(request: Request, response: Response) -> Certificate:
        response.headers.update(_NOSTORE)
        leaf = await _upload(request)
        info = _describe("imported", leaf, state)
        await _store_public(service, [leaf])
        return info

    @router.post("/batch")
    async def batch(request: Request, response: Response) -> list[Certificate]:
        response.headers.update(_NOSTORE)
        if request.headers.get("content-type", "").split(";")[0] != "multipart/form-data":
            raise HTTPException(415, "Expected public certificate files")
        length = request.headers.get("content-length", "")
        if (
            not length.isascii()
            or not length.isdecimal()
            or len(length) > 8
            or request.headers.get("transfer-encoding")
        ):
            raise HTTPException(411, "Content-Length required")
        if int(length) > 17 * _MAX:
            raise HTTPException(413, "Batch too large")
        leaves = []
        async with request.form(max_files=16, max_fields=0, max_part_size=_MAX) as form:
            for label, part in form.multi_items():
                if label != "file" or not isinstance(part, UploadFile):
                    raise HTTPException(422, "Expected certificate files")
                try:
                    leaves.append(_read(await part.read(_MAX + 1)))
                except _INVALID:
                    raise HTTPException(422, "Expected individual public certificates") from None
        if not leaves:
            raise HTTPException(422, "Empty batch")
        summaries = [_describe("imported", leaf, state) for leaf in leaves]
        await _store_public(service, leaves)
        return summaries

    @router.put("/staged/{generation}")
    async def stage(generation: Generation, body: Selection, response: Response) -> Staged:
        response.headers.update(_NOSTORE)
        async with service._write, service._sessions.begin() as session:
            imported = {}
            for kind, key in (("ca", body.ca), ("server", body.server)):
                if not key:
                    continue
                row = await session.get(_Public, key)
                if not row:
                    raise HTTPException(404, "Unknown imported certificate")
                leaf = _read(row.der)
                eligible = _ca_candidate(leaf) if kind == "ca" else _server_candidate(leaf)
                if not eligible or _sha(leaf) != key:
                    raise HTTPException(422, "Certificate type does not match slot")
                imported[key] = leaf
            existing = await session.get(_Staged, generation)
            if not body.ca and not body.server:
                if existing:
                    await session.delete(existing)
            elif existing:
                existing.ca, existing.server = body.ca, body.server
            else:
                session.add(_Staged(generation=generation, ca=body.ca, server=body.server))
        return _staged(body.ca, body.server, imported)

    @router.get("/{fingerprint}/pem")
    async def export(fingerprint: str) -> Response:
        leaf = await lookup(fingerprint)
        return Response(
            leaf.public_bytes(serialization.Encoding.PEM),
            media_type="application/x-pem-file",
            headers={
                **_NOSTORE,
                "Content-Disposition": 'attachment; filename="public.pem"',
                "X-Content-Type-Options": "nosniff",
            },
        )

    @router.get("/{fingerprint}/der")
    async def export_der(fingerprint: str) -> Response:
        """Binary form, as copied to speakers with custom firmware."""
        leaf = await lookup(fingerprint)
        name = "ca.der" if _ca(leaf) else "public.der"
        return Response(
            leaf.public_bytes(serialization.Encoding.DER),
            media_type="application/pkix-cert",
            headers={
                **_NOSTORE,
                "Content-Disposition": f'attachment; filename="{name}"',
                "X-Content-Type-Options": "nosniff",
            },
        )

    @router.delete("/{fingerprint}", status_code=204)
    async def remove(fingerprint: str) -> None:
        async with service._write, service._sessions.begin() as session:
            row = await session.get(_Public, fingerprint)
            if row is None:
                raise HTTPException(404)
            if await session.scalar(
                select(_Staged.generation).where(
                    or_(_Staged.ca == fingerprint, _Staged.server == fingerprint)
                )
            ):
                raise HTTPException(409, "Clear staged assignments first")
            await session.delete(row)

    @router.post("/{fingerprint}/profile", status_code=204)
    async def provision(fingerprint: str, payload: _Profile) -> None:
        leaf = await lookup(fingerprint)
        if not _describe("client", leaf, state).may_provision:
            raise HTTPException(422, "Select a current client certificate")
        with TemporaryDirectory(prefix="grizzlycloud-public-") as directory:
            cert = Path(directory) / "public.der"
            cert.write_bytes(leaf.public_bytes(serialization.Encoding.DER))
            await service.boxes.provision(service, cert, payload.name, service.boxes.defaults)

    app.include_router(router)
