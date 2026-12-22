"""A device-only TLS socket shared by HTTP/1.1 and raw RTNL connections."""

import asyncio
import hashlib
import logging
import ssl
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from weakref import WeakKeyDictionary

import uvicorn
from cryptography import x509
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy.exc import SQLAlchemyError
from uvicorn.protocols.http.h11_impl import H11Protocol
from uvicorn.server import ServerState

from .boxes import Diagnostics
from .device import create_device_app, record_rtnl
from .service import DeviceEndpoint, Service
from .wire import BoxSettings

log = logging.getLogger(__name__)
_DEFAULT_SETTINGS = BoxSettings()
_CERT_EXPIRY: WeakKeyDictionary[ssl.SSLContext, str] = WeakKeyDictionary()


_REPORTS: WeakKeyDictionary[ssl.SSLContext, Diagnostics] = WeakKeyDictionary()
_SCHEMES = {
    0x0201: "RSA PKCS#1 / SHA-1",
    0x0401: "RSA PKCS#1 / SHA-256",
    0x0501: "RSA PKCS#1 / SHA-384",
    0x0601: "RSA PKCS#1 / SHA-512",
    0x0403: "ECDSA / SHA-256",
    0x0503: "ECDSA / SHA-384",
    0x0603: "ECDSA / SHA-512",
    0x0804: "RSA-PSS / SHA-256",
    0x0805: "RSA-PSS / SHA-384",
    0x0806: "RSA-PSS / SHA-512",
    0x0807: "Ed25519",
    0x0808: "Ed448",
}


def _observe_signature(
    peer: ssl.SSLObject, direction: str, version: int, content_type: int, kind: int, data: bytes
) -> None:
    """Optional CPython trace. Keep only the public CertificateVerify scheme ID."""
    if direction != "read" or content_type != 22 or kind != 15 or not isinstance(peer, _DeviceTLS):
        return
    if version not in (ssl.TLSVersion.TLSv1_2, ssl.TLSVersion.TLSv1_3):
        return
    if len(data) < 9 or data[0] != 15 or int.from_bytes(data[1:4], "big") != len(data) - 4:
        return
    if int.from_bytes(data[6:8], "big") != len(data) - 8:
        return
    scheme = int.from_bytes(data[4:6], "big")
    peer.client_scheme = _SCHEMES.get(scheme, f"0x{scheme:04X}")


class _DeviceTLS(ssl.SSLObject):
    """Report TLS negotiation errors without addresses, certificate subjects or keys."""

    client_scheme: str | None = None
    reported: bool = False

    def do_handshake(self) -> None:
        try:
            super().do_handshake()
        except (ssl.SSLWantReadError, ssl.SSLWantWriteError):
            raise
        except ssl.SSLError as error:
            reason = error.reason or type(error).__name__
            info = _REPORTS.get(self.context)
            if info is not None and not self.reported:
                self.reported = True
                info.tls_rejections += 1
                info.last_tls_error = reason
                info.last_tls_error_at = datetime.now(UTC).isoformat()
                info.rejected_signature = self.client_scheme
            if isinstance(error, ssl.SSLCertVerificationError):
                log.warning("Device TLS handshake rejected: %s (%d)", reason, error.verify_code)
            else:
                log.warning("Device TLS handshake rejected: %s", reason)
            raise


def _allow_cc3200_signature(context: ssl.SSLContext) -> None:
    """Accept RSA/SHA-1 in CertificateVerify, the only signature the CC3200 produces.

    OpenSSL 3 excludes SHA-1 signatures above security level 0, and that level also covers
    key and certificate strength. The cipher list stays unchanged. Use this for the device
    listener only, where a peer must also present a certificate from the pinned trust.
    """
    names = [c["name"] for c in context.get_ciphers() if c["protocol"] != "TLSv1.3"]
    context.set_ciphers(":".join(names) + ":@SECLEVEL=0")


def _acceptable(der: bytes) -> bool:
    """Restore the certificate strength rules that OpenSSL skips at security level 0."""
    try:
        leaf = x509.load_der_x509_certificate(der)
        key = leaf.public_key()
        digest = leaf.signature_hash_algorithm
    except (ValueError, UnsupportedAlgorithm):
        return False
    if isinstance(key, rsa.RSAPublicKey) and key.key_size < 2048:
        return False
    return not isinstance(digest, hashes.MD5)


def server_context(cert: Path, key: Path, trust: Path, chain: Path | None = None) -> ssl.SSLContext:
    """Load user-managed PEMs. Trust only the designated device issuer or leaf."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    # The CC3200 only speaks TLS 1.2. Nothing newer needs the relaxed level.
    context.minimum_version = context.maximum_version = ssl.TLSVersion.TLSv1_2
    _allow_cc3200_signature(context)
    context.sslobject_class = _DeviceTLS
    if hasattr(context, "_msg_callback"):
        context._msg_callback = _observe_signature
    with tempfile.TemporaryDirectory(prefix="grizzlycloud-tls-") as work:
        if chain is not None:
            full = Path(work) / "chain.pem"
            full.write_bytes(cert.read_bytes().strip() + b"\n" + chain.read_bytes())
            cert = full
        # Some server exports use DER even with a .pem suffix. CPython's
        # SSLContext only accepts PEM keys. Keep the converted copy transient.
        raw = key.read_bytes()
        if not raw.lstrip().startswith(b"-----BEGIN"):
            material = serialization.load_der_private_key(raw, password=None)
            with tempfile.NamedTemporaryFile(dir=work, delete=False) as output:
                output.write(
                    material.private_bytes(
                        serialization.Encoding.PEM,
                        serialization.PrivateFormat.PKCS8,
                        serialization.NoEncryption(),
                    )
                )
                key = Path(output.name)
        context.load_cert_chain(cert, key)
        leaf = x509.load_pem_x509_certificate(cert.read_bytes())
        _CERT_EXPIRY[context] = leaf.not_valid_after_utc.isoformat()
    if trust.suffix.lower() == ".der":
        context.load_verify_locations(cadata=trust.read_bytes())
    else:
        context.load_verify_locations(cafile=str(trust))
    context.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    context.verify_mode = ssl.CERT_REQUIRED
    return context


class _SpeakerProtocol(H11Protocol):
    """Select the protocol exactly once, after authenticating the peer."""

    def __init__(self, service: Service, config: uvicorn.Config, state: ServerState):
        super().__init__(config, state, {})
        self.service = service
        self.binary: bool | None = None
        self.buffer = bytearray()
        self.pending: asyncio.Task[None] | None = None
        self.idle: asyncio.TimerHandle | None = None
        self.box = ""

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        if not isinstance(transport, asyncio.Transport):
            transport.close()
            return
        super().connection_made(transport)
        peer = transport.get_extra_info("ssl_object")
        der = peer.getpeercert(binary_form=True) if peer else None
        if not der or len(self.connections) > 64:
            transport.close()
            return
        if not _acceptable(der):
            log.warning("Device certificate rejected: key or signature too weak")
            info = self.service.boxes.diagnostics
            info.tls_rejections += 1
            info.last_tls_error = "WEAK_DEVICE_CERTIFICATE"
            info.last_tls_error_at = datetime.now(UTC).isoformat()
            transport.close()
            return
        identity = hashlib.sha256(der).hexdigest()
        self.app_state["device_key"] = identity
        self.box = "Box-" + identity[:12]
        if not self.service.boxes.connected(transport, self.box):
            self.box = ""
            transport.close()
            return
        self.service.boxes.diagnostics.last_client_signature = getattr(peer, "client_scheme", None)
        self.app_state["box_id"] = self.box
        self.idle = self.loop.call_later(15, transport.close)

    def connection_lost(self, exc: Exception | None) -> None:
        if self.idle:
            self.idle.cancel()
        self.service.boxes.disconnected(self.transport)
        super().connection_lost(exc)

    def data_received(self, data: bytes) -> None:
        if not data or not self.box:
            return
        if self.binary is None:
            self.binary = data[0] == 0
        if self.idle:
            self.idle.cancel()
        self.idle = self.loop.call_later(300, self.transport.close)
        if not self.binary:
            super().data_received(data)
            return
        if len(self.buffer) + len(data) > 512 * 1024:
            self.transport.close()
            return
        self.buffer.extend(data)
        if self.pending is None or self.pending.done():
            self.pending = self.loop.create_task(self._drain())
            self.tasks.add(self.pending)
            self.pending.add_done_callback(self.tasks.discard)

    async def _drain(self) -> None:
        try:
            while len(self.buffer) >= 4:
                if not self.service.boxes.allowed(self.box):
                    self.transport.close()
                    return
                length = int.from_bytes(self.buffer[:4], "big")
                if not 1 <= length <= 65535:
                    raise ValueError("Invalid frame length")
                if len(self.buffer) < 4 + length:
                    break
                frame = bytes(self.buffer[4 : 4 + length])
                del self.buffer[: 4 + length]
                await record_rtnl(self.service, self.box, frame)
        except ValueError:
            self.service.boxes.diagnostics.malformed_frames += 1
            self.transport.close()
        except (SQLAlchemyError, OSError):
            log.error("Device event processing failed")
            self.transport.close()


@asynccontextmanager
async def listen(
    service: Service,
    context: ssl.SSLContext,
    host: str,
    port: int,
    settings: BoxSettings = _DEFAULT_SETTINGS,
) -> AsyncIterator[asyncio.AbstractServer]:
    if context.verify_mode != ssl.CERT_REQUIRED:
        raise ValueError("Device listener requires mutual TLS")
    app = create_device_app(service, settings)
    config = uvicorn.Config(
        app,
        http="h11",
        ws="none",
        proxy_headers=False,
        access_log=False,
        log_config=None,
        server_header=False,
        date_header=False,
        timeout_keep_alive=30,
        h11_max_incomplete_event_size=8192,
    )
    config.load()
    state = ServerState()
    server = await asyncio.get_running_loop().create_server(
        lambda: _SpeakerProtocol(service, config, state),
        host,
        port,
        ssl=context,
        ssl_handshake_timeout=10,
        ssl_shutdown_timeout=3,
    )
    service.device = DeviceEndpoint(
        port=server.sockets[0].getsockname()[1],
        speaker=(settings.speaker + 1) * 25,
        headphones=(settings.headphones + 1) * 25,
    )
    info = service.boxes.diagnostics
    _REPORTS[context] = info
    info.listening, info.port = True, service.device.port
    info.certificate_expires_at = _CERT_EXPIRY.get(context)
    try:
        yield server
    finally:
        _REPORTS.pop(context, None)
        info.listening, info.port = False, None
        service.device = None
        server.close()
        for connection in tuple(state.connections):
            connection.shutdown()
        if state.tasks:
            _, pending = await asyncio.wait(tuple(state.tasks), timeout=5)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
        try:
            async with asyncio.timeout(5):
                await server.wait_closed()
        except TimeoutError:
            if hasattr(server, "abort_clients"):
                server.abort_clients()
