"""Operator configuration for the single, loopback-restricted administration listener."""

import argparse
import re
import ssl
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import uvicorn
from cryptography import x509
from fastapi import FastAPI
from pydantic import BaseModel

_LOCAL_URL = re.compile(r"(https?)://(127\.0\.0\.1|localhost)(?::([1-9][0-9]{0,4}))?/?")


class WebConfigError(ValueError):
    """Startup error safe to report without revealing credential contents."""


def options(parser: argparse.ArgumentParser) -> None:
    ports = parser.add_mutually_exclusive_group()
    ports.add_argument("--port", type=int, default=8787, help="Local HTTP administration port")
    ports.add_argument("--https-port", type=int, help="Serve administration exclusively over HTTPS")
    parser.add_argument("--https-cert", type=Path, help="Administration certificate chain PEM")
    parser.add_argument("--https-key", type=Path, help="Separate administration private key PEM")
    parser.add_argument("--host-url", help="Canonical local administration URL for OpenAPI")


def validate(args: argparse.Namespace) -> None:
    parts = (args.https_port, args.https_cert, args.https_key)
    if any(v is not None for v in parts) and any(v is None for v in parts):
        raise WebConfigError("Provide --https-port, --https-cert and --https-key together")
    port = args.port if args.https_port is None else args.https_port
    if not 1 <= port <= 65535:
        raise WebConfigError("Administration port must be between 1 and 65535")
    if args.https_port and args.device_host and args.device_port == port:
        raise WebConfigError("Use separate ports for administration and speaker traffic")
    if args.host_url is not None:
        match = _LOCAL_URL.fullmatch(args.host_url)
        if not match or match[1] != ("https" if args.https_port else "http"):
            raise WebConfigError("Provide a matching local URL using localhost or 127.0.0.1")
        external = int(match[3] or (443 if args.https_port else 80))
        if external > 65535 or (not args.container and external != port):
            raise WebConfigError("The host URL port must match the administration port")


class WebInfo(BaseModel):
    host_url: str
    admin_port: int
    https_web_port: int | None


@dataclass(frozen=True)
class Listener:
    info: WebInfo
    context: ssl.SSLContext | None
    explicit_url: bool

    def config(self, app: FastAPI, container: bool) -> uvicorn.Config:
        context = self.context
        return uvicorn.Config(
            app,
            host="0.0.0.0" if container else "127.0.0.1",
            port=self.info.admin_port,
            ssl_context_factory=(lambda *_: context) if context is not None else None,
            proxy_headers=False,
            access_log=False,
            timeout_graceful_shutdown=4,
        )

    def register(self, app: FastAPI) -> None:
        if self.explicit_url:
            app.servers = [{"url": self.info.host_url}]

        @app.get("/api/system/web", tags=["Administration"])
        async def web() -> WebInfo:
            return self.info


def _context(args: argparse.Namespace, host: str | None) -> tuple[ssl.SSLContext, str]:
    cert: Path = args.https_cert.resolve(strict=True)
    key: Path = args.https_key.resolve(strict=True)
    if not cert.is_file() or not key.is_file() or cert.samefile(key):
        raise WebConfigError("Use separate administration PEM files")
    public = args.web.resolve()
    if cert.is_relative_to(public) or key.is_relative_to(public) or key.stat().st_nlink != 1:
        raise WebConfigError(
            "Keep both administration PEM files private and outside the web directory"
        )
    devices = (args.data / "device-certs").resolve()
    if key.is_relative_to(devices) or cert.is_relative_to(devices):
        raise WebConfigError(
            "Keep administration credentials outside the device certificate directory"
        )
    for path in (args.cert, args.key, args.chain, args.trust, args.profile_cert):
        if path and path.exists() and (path.samefile(cert) or path.samefile(key)):
            raise WebConfigError("Use independent administration and device credentials")

    leaf = x509.load_pem_x509_certificate(cert.read_bytes())
    if not leaf.not_valid_before_utc <= datetime.now(UTC) <= leaf.not_valid_after_utc:
        raise WebConfigError("The administration certificate is outside its validity period")
    names = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    local = set()
    if "127.0.0.1" in {str(ip) for ip in names.get_values_for_type(x509.IPAddress)}:
        local.add("127.0.0.1")
    if "localhost" in {name.lower() for name in names.get_values_for_type(x509.DNSName)}:
        local.add("localhost")
    selected = host or ("127.0.0.1" if "127.0.0.1" in local else "localhost")
    if selected not in local:
        raise WebConfigError("Administration certificate must cover the selected local host")

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.set_alpn_protocols(["http/1.1"])
    # Avoid an interactive passphrase prompt in an unattended process.
    context.load_cert_chain(cert, key, password=lambda: b"")
    return context, selected


def prepare(args: argparse.Namespace) -> Listener:
    validate(args)
    match = _LOCAL_URL.fullmatch(args.host_url or "")
    host = match[2] if match else None
    context = None
    if args.https_port is not None:
        try:
            context, host = _context(args, host)
        except WebConfigError:
            raise
        except (OSError, ValueError, RuntimeError, x509.ExtensionNotFound) as exc:
            raise WebConfigError(
                "Cannot load administration PEM chain and matching private key"
            ) from exc
    port = args.https_port or args.port
    scheme = "https" if context else "http"
    url = args.host_url.rstrip("/") if args.host_url else f"{scheme}://{host or '127.0.0.1'}:{port}"
    return Listener(
        WebInfo(host_url=url, admin_port=port, https_web_port=args.https_port),
        context,
        bool(args.host_url),
    )
