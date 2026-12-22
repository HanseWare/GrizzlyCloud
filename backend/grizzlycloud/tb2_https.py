"""Independent, opt-in V3 HTTPS endpoint with exact client certificate enrollment."""

import argparse
import asyncio
import hashlib
import ipaddress
import ssl
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from weakref import WeakKeyDictionary

import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from fastapi import FastAPI, HTTPException, Response
from uvicorn.protocols.http.h11_impl import H11Protocol
from uvicorn.server import ServerState

from . import authority, device_v3
from .device import _DeviceAccess
from .device_cloud import Cloud
from .service import Service

_roots: WeakKeyDictionary[Service, bytes] = WeakKeyDictionary()


def options(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group("Separate Toniebox 2 device HTTPS")
    group.add_argument("--tb2-host", type=ipaddress.ip_address)
    group.add_argument("--tb2-port", type=int, default=9444)
    group.add_argument("--tb2-cert", type=Path)
    group.add_argument("--tb2-key", type=Path)
    group.add_argument("--tb2-server-name")
    group.add_argument("--tb2-ca", type=Path)
    group.add_argument("--tb2-trust", type=Path, action="append", default=[])
    group.add_argument("--create-tb2-certificates", action="store_true")


def validate(args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    provided = [args.tb2_cert, args.tb2_key, args.tb2_ca]
    if not 1 <= args.tb2_port <= 65535:
        parser.error("Invalid TB2 port")
    if args.tb2_server_name and (
        not args.create_tb2_certificates
        or not all(
            label
            and len(label) <= 63
            and label.isascii()
            and label.replace("-", "").isalnum()
            and not label.startswith("-")
            and not label.endswith("-")
            for label in args.tb2_server_name.split(".")
        )
    ):
        parser.error("Provide a DNS name only for a generated TB2 certificate")
    if args.create_tb2_certificates and not (args.tb2_server_name or args.tb2_host):
        parser.error("Provide the intended --tb2-server-name or --tb2-host")
    if args.create_tb2_certificates and any(provided):
        parser.error("Choose either generated or operator-supplied TB2 files")
    if any(provided) and not all(provided):
        parser.error("Provide --tb2-cert, --tb2-key and --tb2-ca together")
    if bool(args.tb2_host) != bool(args.tb2_trust) or (
        args.tb2_host and not (all(provided) or args.create_tb2_certificates)
    ):
        parser.error(
            "TB2 requires an explicit IP address, client leaves and a server certificate set"
        )
    if args.tb2_host and (
        args.tb2_host.is_unspecified or args.tb2_host.is_multicast or args.inspect_credentials
    ):
        parser.error("Choose a specific TB2 address outside inspection mode")


def _leaf(path: Path) -> x509.Certificate:
    raw = path.read_bytes()
    cert = (
        x509.load_pem_x509_certificate(raw)
        if raw.lstrip().startswith(b"-----BEGIN")
        else x509.load_der_x509_certificate(raw)
    )
    if not cert.not_valid_before_utc <= datetime.now(UTC) <= cert.not_valid_after_utc:
        raise ValueError("Certificate outside validity period")
    return cert


def prepare(service: Service, args: argparse.Namespace) -> tuple[ssl.SSLContext, set[str]] | None:
    cert, key, ca = args.tb2_cert, args.tb2_key, args.tb2_ca
    if args.create_tb2_certificates:
        names: list[x509.GeneralName] = []
        if args.tb2_host:
            names.append(x509.IPAddress(args.tb2_host))
        if args.tb2_server_name:
            names.append(x509.DNSName(args.tb2_server_name))
        generated = authority.ensure(service.data_dir / "device-certs-tb2", names=names)
        cert, key, ca = generated.cert, generated.key, generated.ca
    if not cert:
        return None
    if any(
        other and other.exists() and key.samefile(other) for other in (args.key, args.https_key)
    ):
        raise ValueError("Use a separate TB2 server key")
    root = _leaf(ca)
    if not root.extensions.get_extension_for_class(x509.BasicConstraints).value.ca:
        raise ValueError("Expected a TB2 CA")
    server = _leaf(cert)
    server.verify_directly_issued_by(root)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.verify_mode = ssl.CERT_REQUIRED
    context.set_alpn_protocols(["http/1.1"])
    context.load_cert_chain(cert, key, password=lambda: b"")
    pins = set()
    for path in args.tb2_trust:
        leaf = _leaf(path)
        try:
            if leaf.extensions.get_extension_for_class(x509.BasicConstraints).value.ca:
                raise ValueError("Only individual TB2 leaves are accepted")
        except x509.ExtensionNotFound:
            pass
        if leaf == server:
            raise ValueError("Server identity cannot enroll as a device")
        context.load_verify_locations(
            cadata=leaf.public_bytes(serialization.Encoding.PEM).decode("ascii")
        )
        pins.add(hashlib.sha256(leaf.public_bytes(serialization.Encoding.DER)).hexdigest())
    context.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    _roots[service] = root.public_bytes(serialization.Encoding.DER)
    return context, pins


def install(app: FastAPI, service: Service) -> None:
    @app.get("/api/setup/tb2", tags=["Certificates"])
    async def status() -> dict[str, bool | str | int | None]:
        ca = _roots.get(service)
        return {
            "sha256": hashlib.sha256(ca).hexdigest() if ca else None,
            "port": service.boxes.diagnostics.tb2_port,
        }

    @app.get("/api/setup/tb2/ca.der", tags=["Certificates"])
    async def export() -> Response:
        if service not in _roots:
            raise HTTPException(404)
        return Response(
            _roots[service],
            media_type="application/pkix-cert",
            headers={
                "Content-Disposition": 'attachment; filename="ca.der"',
                "Cache-Control": "no-store",
            },
        )


@asynccontextmanager
async def endpoint(
    service: Service, host: str, port: int, context: ssl.SSLContext, pins: set[str]
) -> AsyncIterator[int]:
    if context.verify_mode != ssl.CERT_REQUIRED or not pins:
        raise ValueError("No enrolled TB2 clients")
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False)
    app.add_middleware(_DeviceAccess, service=service)
    cloud = Cloud()
    cloud.configure(service)
    device_v3.install(app, service, cloud)
    config = uvicorn.Config(
        app,
        access_log=False,
        log_config=None,
        proxy_headers=False,
        ws="none",
        lifespan="off",
        limit_concurrency=32,
        timeout_keep_alive=10,
    )
    config.load()
    state = ServerState()
    peers: set[asyncio.Transport] = set()

    class Protocol(H11Protocol):
        def connection_made(self, transport: asyncio.BaseTransport) -> None:
            if not isinstance(transport, asyncio.Transport):
                transport.close()
                return
            super().connection_made(transport)
            self.access_log = False
            peer = transport.get_extra_info("ssl_object")
            der = peer.getpeercert(binary_form=True) if peer else None
            if not der or (fingerprint := hashlib.sha256(der).hexdigest()) not in pins:
                transport.abort()
                return
            box = "Box-" + fingerprint[:12]
            if not service.boxes.connected(transport, box):
                transport.abort()
                return
            peers.add(transport)
            self.app_state = {"box_id": box, "device_key": fingerprint}

        def connection_lost(self, exc: Exception | None) -> None:
            if self.transport in peers:
                peers.remove(self.transport)
                service.boxes.disconnected(self.transport)
            super().connection_lost(exc)

    server = await asyncio.get_running_loop().create_server(
        lambda: Protocol(config, state, {}), host, port, ssl=context, ssl_handshake_timeout=8
    )
    info = service.boxes.diagnostics
    previous = info.listening
    info.listening = True
    actual = int(server.sockets[0].getsockname()[1])
    info.tb2_port = actual
    try:
        yield actual
    finally:
        server.close()
        for peer in list(peers):
            peer.abort()
        for task in list(state.tasks):
            task.cancel()
        await asyncio.gather(*list(state.tasks), return_exceptions=True)
        await server.wait_closed()
        info.tb2_port = None
        info.listening = previous
