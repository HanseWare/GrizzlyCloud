"""Create an inactive upstream route from external certificate paths, entirely offline."""

import argparse
import json
import os
from datetime import UTC, datetime
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from grizzlycloud.device_cloud import _Route


def render(*, cert: Path, key: Path, trust: Path, origin: str = "https://prod.de.tbs.toys") -> str:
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
    profile = {
        "box": identifier,
        "origin": origin,
        "cert": str(cert.resolve()),
        "key": str(key.resolve()),
        "trust": str(trust.resolve()),
        "enabled": True,
        "start_disabled": True,
        "all_tags": True,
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
        "# For a narrower policy use all_tags = false and add ruids = [...] below.",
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


def main() -> int:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--cert", type=Path, required=True, help="Public client certificate (DER or PEM)"
    )
    cli.add_argument("--key", type=Path, required=True, help="Path to its matching key")
    cli.add_argument(
        "--trust", type=Path, required=True, help="Trust anchor for the external service"
    )
    cli.add_argument("--origin", default="https://prod.de.tbs.toys")
    cli.add_argument(
        "--out", type=Path, required=True, help="New private TOML path outside this checkout"
    )
    args = cli.parse_args()
    try:
        if args.out.resolve().is_relative_to(Path(__file__).resolve().parents[1]):
            raise ValueError("Choose a private destination outside the checkout")
        content = render(cert=args.cert, key=args.key, trust=args.trust, origin=args.origin)
        create(args.out, content)
    except FileExistsError:
        cli.error("Destination exists. Refusing to overwrite an existing profile.")
    except (OSError, ValueError):
        cli.error("Check private paths, destination, certificates and HTTPS origin")
    print("Private route created. No network request made. Private key not read.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
