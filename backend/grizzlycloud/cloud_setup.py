"""Create an inactive upstream route from external certificate paths, entirely offline."""

import argparse
import ipaddress
import json
import os
import socket
from datetime import UTC, datetime
from pathlib import Path

import httpx
from cryptography import x509
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes

from .device_cloud import Cloud, _Route
from .service import Service

OFFICIAL = "https://prod.de.tbs.toys"


def render(
    *,
    cert: Path,
    key: Path,
    trust: Path,
    origin: str = OFFICIAL,
    ruids: list[str] | None = None,
    relative_to: Path | None = None,
    stream_content: bool = False,
) -> str:
    """Only parse public certificates. TLS loads the key at device-listener startup."""
    for path in (cert, key, trust):
        if not path.is_file():
            raise ValueError("Missing client certificate, key or upstream trust file")
    raw = cert.read_bytes()
    leaf = (
        x509.load_pem_x509_certificate(raw)
        if raw.lstrip().startswith(b"-----BEGIN")
        else x509.load_der_x509_certificate(raw)
    )
    now = datetime.now(UTC)
    if not leaf.not_valid_before_utc <= now <= leaf.not_valid_after_utc:
        raise ValueError("Client certificate is not currently valid")
    roots = trust.read_bytes()
    if roots.lstrip().startswith(b"-----BEGIN"):
        x509.load_pem_x509_certificates(roots)
    else:
        x509.load_der_x509_certificate(roots)
    identifier = "Box-" + leaf.fingerprint(hashes.SHA256()).hex()[:12]

    def location(file: Path) -> str:
        if relative_to is None:
            return str(file.resolve())
        return file.resolve().relative_to(relative_to.resolve()).as_posix()

    profile = {
        "box": identifier,
        "origin": origin,
        "cert": location(cert),
        "key": location(key),
        "trust": location(trust),
        "enabled": True,
        "start_disabled": True,
        "all_tags": ruids is None,
        "ruids": sorted({r.lower() for r in ruids or []}),
        "stream_content": stream_content,
        "progressive_cache": not stream_content,
        "content_v2": True,
        "freshness": True,
        "content_v1": False,
        "claim": False,
        "time": False,
        "log": False,
        "ota_check": False,
        "ota_delivery": False,
        "cloud_reset": False,
        "cache_seconds": 86400,
    }
    _Route.model_validate(profile)
    lines = [
        "# Keep outside the source tree. No passwords, keys or tokens are embedded.",
        "# This sets an upper bound. New profiles start with the master switch off.",
        "# Existing saved switches for this speaker remain effective.",
        "# For a narrower policy keep all_tags = false and list each permitted rUID.",
        "[[route]]",
    ]
    for name, value in profile.items():
        lines.append(f"{name} = {json.dumps(value, ensure_ascii=False)}")
    return "\n".join(lines) + "\n"


def create(target: Path, content: str) -> None:
    with os.fdopen(
        os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8"
    ) as file:
        file.write(content)


def check(path: Path, *, dns: bool = False) -> list[str]:
    """Exercise the same route validation and credential loading as the service.

    Never open a listener, read the library, send a request or print identifiers.
    """
    service = Service(path.resolve().parent)
    cloud = Cloud()
    cloud.configure(service, config_file=path)
    results = []
    for i, (box, source) in enumerate(cloud.sources.items(), 1):
        flags = service.boxes.cloud_limits[box]
        defaults = service.boxes.cloud_defaults[box]
        mode = (
            "direct"
            if source.stream_content
            else ("stream and cache" if source.progressive_cache else "cache")
        )
        scope = "E00403 plus list" if flags["all_tags"] else "explicit list only"
        state = "on" if defaults["enabled"] else "off"
        features = [
            key for key, value in flags.items() if value and key not in {"enabled", "all_tags"}
        ]
        results.append(
            f"Route {i} OK. Default {state}. Audio mode {mode}. Scope {scope} "
            f"({len(source.permitted)} listed). Allowed features {', '.join(features) or 'none'}."
        )
        if dns:
            origin = httpx.URL(source.origin)
            if origin.host != httpx.URL(OFFICIAL).host:
                raise ValueError("DNS checks only support the official hostname")
            addresses = socket.getaddrinfo(origin.host, origin.port or 443, type=socket.SOCK_STREAM)
            if not addresses or any(
                not (ip := ipaddress.ip_address(row[4][0])).is_global or ip.is_multicast
                for row in addresses
            ):
                raise ValueError("The vendor hostname must resolve to a public address")
            results.append("Public DNS destination confirmed. No connection made.")
    return results


def main() -> int:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", type=Path, help="Check a private route and key locally")
    cli.add_argument("--dns", action="store_true", help="Also resolve the official hostname")
    cli.add_argument("--cert", type=Path, help="Public client certificate (DER or PEM)")
    cli.add_argument("--key", type=Path, help="Path to its matching key")
    cli.add_argument("--trust", type=Path, help="Trust anchor for the external service")
    cli.add_argument("--origin", default=OFFICIAL)
    cli.add_argument("--out", type=Path, help="New TOML file outside the checkout")
    cli.add_argument(
        "--allow-ruid", action="append", help="Only forward the listed rUIDs. Repeat as needed."
    )
    cli.add_argument(
        "--relative",
        action="store_true",
        help="Require files below the TOML directory and write portable paths",
    )
    cli.add_argument("--stream", action="store_true", help="Relay audio without a persistent cache")
    args = cli.parse_args()
    try:
        if args.check is not None:
            if (
                any(
                    [
                        args.out,
                        args.cert,
                        args.key,
                        args.trust,
                        args.allow_ruid,
                        args.relative,
                        args.stream,
                    ]
                )
                or args.origin != OFFICIAL
            ):
                cli.error("Use --check with only the optional --dns switch")
            for line in check(args.check, dns=args.dns):
                print(line)
            print("No request sent. Saved per-speaker settings can override the default.")
            return 0
        if not (args.out and args.cert and args.key and args.trust) or args.dns:
            cli.error("Provide --out, --cert, --key and --trust, or use --check")
        root = Path(__file__).resolve().parents[2]
        if (root / "pyproject.toml").is_file() and args.out.resolve().is_relative_to(root):
            raise ValueError("Choose a private destination outside the checkout")
        content = render(
            cert=args.cert,
            key=args.key,
            trust=args.trust,
            origin=args.origin,
            ruids=args.allow_ruid,
            relative_to=args.out.parent if args.relative else None,
            stream_content=args.stream,
        )
        create(args.out, content)
    except FileExistsError:
        cli.error("Destination exists. Refusing to overwrite an existing profile.")
    except (OSError, ValueError, TypeError, RuntimeError, UnsupportedAlgorithm, httpx.InvalidURL):
        cli.error(
            "Check file permissions, certificates, matching key, route policy and destination. If using --dns, verify public DNS resolution."
        )
    print("Private route created. No network request made. Private key not read.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
