"""Isolated test libraries with a local-only administration server."""

import asyncio
import os
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from grizzlycloud import accounts
from grizzlycloud.__main__ import arguments, run
from grizzlycloud.service import Service


def preview_profile(folder: Path) -> Path:
    """Generate an ephemeral public leaf. Preview mode never opens upstream credentials."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "e2e.invalid")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(1)
        .not_valid_before(now)
        .not_valid_after(now + timedelta(hours=1))
        .sign(key, hashes.SHA256())
    )
    public = folder / "test.der"
    public.write_bytes(cert.public_bytes(serialization.Encoding.DER))
    policy = folder / "test.toml"
    policy.write_text(
        f"""[[route]]
box = "Box-{cert.fingerprint(hashes.SHA256()).hex()[:12]}"
origin = "https://e2e.invalid"
cert = "unused.pem"
key = "unused.pem"
trust = "unused.pem"
start_disabled = true
time = true
freshness = true
content_v2 = true
all_tags = true
ota_check = true
ota_delivery = true
cloud_reset = true
""",
        encoding="utf-8",
    )
    os.environ["GRIZZLYCLOUD_UPSTREAM_CONFIG"] = str(policy)
    return public


async def serve(folder: Path, secure: bool) -> None:
    sys.argv = [sys.argv[0]]
    os.environ.pop("GRIZZLYCLOUD_UPSTREAM_CONFIG", None)
    os.environ.pop("GRIZZLYCLOUD_BOX_MQTT", None)
    args = arguments()
    assert not args.device_host
    args.data = folder
    if web := os.environ.get("GRIZZLYCLOUD_E2E_WEB"):
        args.web = Path(web)
    args.port = 18788 if secure else 18787
    if secure:
        args.profile_cert = preview_profile(folder)
        args.profile_name = "Pending speaker"
        args.accounts = folder / "test.json"
        accounts.edit(args.accounts, "listener", os.environ["GRIZZLYCLOUD_E2E_PASS"])
        service = Service(folder)
        await service.start()
        try:
            await service.record("box.seen", box="test-box")
            await service.record("playback.started", box="test-box")
            await service.record("playback.stopped", box="test-box")
        finally:
            await service.close()
    await run(args)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="grizzlycloud-e2e-") as tmp:
        asyncio.run(serve(Path(tmp), "--secure" in sys.argv))
