"""Run a local library and optionally the authenticated device endpoint."""

import argparse
import asyncio
import os
from contextlib import AsyncExitStack
from pathlib import Path

import uvicorn
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.staticfiles import StaticFiles

from . import admin_https, authority, certificates, device_setup, preferences, tb2_https
from .api import create_app
from .device_cloud import Cloud
from .service import Service
from .tls import listen, server_context
from .wire import BoxSettings


def arguments() -> argparse.Namespace:
    default = (
        Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share") / "GrizzlyCloud"
    )
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=default)
    parser.add_argument("--accounts", type=Path, help="Require a private administrator file")
    parser.add_argument("--web", type=Path, default=Path("frontend/dist"))
    admin_https.options(parser)
    tb2_https.options(parser)
    parser.add_argument(
        "--container", action="store_true", help="Bind admin inside an isolated container"
    )
    parser.add_argument(
        "--device-host", help="Explicit device interface. Omit to disable device TLS."
    )
    parser.add_argument(
        "--profile-cert",
        type=Path,
        help="Prepare a new profile from the public speaker certificate. Does not grant access.",
    )
    parser.add_argument("--profile-name", default="", help="Initial display name for a new profile")
    parser.add_argument(
        "--inspect-credentials",
        action="store_true",
        help="Inspect the supplied TLS files at startup without opening a device socket.",
    )
    parser.add_argument("--device-port", type=int, default=443)
    parser.add_argument("--cert", type=Path, help="Server chain PEM")
    parser.add_argument("--chain", type=Path, help="Optional public CA chain PEM")
    parser.add_argument("--key", type=Path, help="Server key (PEM or unencrypted DER)")
    parser.add_argument(
        "--trust", type=Path, help="Allowed device issuer or client leaf (PEM or DER)"
    )
    parser.add_argument(
        "--create-certificates",
        action="store_true",
        help="Use a private CA and server certificate in the data directory. Created if missing.",
    )
    offline = parser.add_argument_group("One-time offline device server import (no listeners)")
    offline.add_argument("--import-device-ca", type=Path, help="Public CA certificate, PEM or DER")
    offline.add_argument(
        "--import-device-cert", type=Path, help="Server leaf certificate, PEM or DER"
    )
    offline.add_argument(
        "--import-device-key", type=Path, help="Matching RSA server key, PEM or DER"
    )
    parser.add_argument("--speaker", type=int, choices=[25, 50, 75, 100], default=25)
    parser.add_argument("--headphones", type=int, choices=[25, 50, 75, 100], default=25)
    parser.add_argument("--led", type=int, choices=[0, 1, 2], default=0)
    parser.add_argument("--disable-skip", action="store_true")
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    tb2_https.validate(args, parser)
    try:
        admin_https.validate(args)
    except admin_https.WebConfigError as exc:
        parser.error(str(exc))
    importing = (args.import_device_ca, args.import_device_cert, args.import_device_key)
    if any(importing):
        if not all(importing):
            parser.error(
                "Supply --import-device-ca, --import-device-cert and --import-device-key together"
            )
        if any(
            (
                args.create_certificates,
                args.device_host,
                args.inspect_credentials,
                args.cert,
                args.key,
                args.chain,
                args.trust,
                args.profile_cert,
                args.tb2_host,
                args.https_port,
            )
        ):
            parser.error("Run certificate import separately from listener and credential options")
        return args
    if args.create_certificates:
        if any((args.cert, args.key, args.chain, args.inspect_credentials)):
            parser.error("--create-certificates replaces --cert, --key and --chain")
        if args.device_host and not args.trust:
            parser.error("Provide --trust with the public certificate of the speaker")
        return args
    credentials = (args.cert, args.key, args.trust)
    if args.device_host and args.inspect_credentials:
        parser.error("Choose inspection or a device listener, never both")
    if any((args.device_host, args.inspect_credentials, args.chain, *credentials)) and not all(
        (args.device_host or args.inspect_credentials, *credentials)
    ):
        parser.error(
            "Provide --device-host or --inspect-credentials with --cert, --key and --trust"
        )
    return args


def _import_server(args: argparse.Namespace) -> None:
    def read(path: Path) -> bytes:
        if path.is_symlink() or not path.is_file():
            raise ValueError
        with path.open("rb") as stream:
            raw = stream.read(65537)
        if not 0 < len(raw) <= 65536:
            raise ValueError
        return raw

    try:
        folder = args.data / "device-certs"
        if args.data.is_symlink() or folder.resolve().is_relative_to(args.web.resolve()):
            raise ValueError
        args.data.mkdir(parents=True, exist_ok=True, mode=0o700)
        authority.adopt(
            folder,
            ca=read(args.import_device_ca),
            cert=read(args.import_device_cert),
            key=read(args.import_device_key),
        )
    except authority.ImportRejected as error:
        raise SystemExit(f"Certificate import rejected ({error})") from None
    except (OSError, ValueError, RuntimeError):
        raise SystemExit(
            "Cannot import certificates. Check file types, paths and permissions."
        ) from None
    print("Device server certificates imported. No listener started.")


async def run(args: argparse.Namespace) -> None:
    if args.import_device_ca:
        await asyncio.to_thread(_import_server, args)
        return
    while await _serve(args):
        # Release resources and recreate the service without invoking a shell or the host.
        await asyncio.sleep(0)


async def _serve(args: argparse.Namespace) -> bool:
    requested = False

    def restart() -> None:
        nonlocal requested
        requested = True
        server.should_exit = True

    web = admin_https.prepare(args)
    cert, key, chain = args.cert, args.key, args.chain
    if args.create_certificates:
        managed = await asyncio.to_thread(authority.ensure, args.data / "device-certs")
        cert, key, chain = managed.cert, managed.key, managed.ca
    service = Service(args.data)
    async with AsyncExitStack() as stack:
        stack.push_async_callback(service.close)
        await service.start()
        settings = BoxSettings(
            speaker=args.speaker // 25 - 1,
            headphones=args.headphones // 25 - 1,
            skip=not args.disable_skip,
            reverse=args.reverse,
            led=args.led,
        )
        service.boxes.defaults = settings
        if args.profile_cert:
            await service.boxes.provision(service, args.profile_cert, args.profile_name, settings)
        if not args.device_host and os.environ.get("GRIZZLYCLOUD_UPSTREAM_CONFIG"):
            Cloud().configure(service, preview=True)
        if args.device_host:
            context = server_context(cert, key, args.trust, chain)
            await stack.enter_async_context(
                listen(service, context, args.device_host, args.device_port, settings)
            )
            print(f"Device mTLS on {args.device_host}:{args.device_port}", flush=True)

        tb2 = await asyncio.to_thread(tb2_https.prepare, service, args)
        if args.tb2_host and tb2:
            await stack.enter_async_context(
                tb2_https.endpoint(service, str(args.tb2_host), args.tb2_port, *tb2)
            )
        preferences.configure(
            service,
            admin_port=web.info.admin_port,
            container=args.container,
            accounts=bool(args.accounts),
            web=(args.web / "index.html").is_file(),
            device_port=args.device_port if args.device_host else None,
        )
        certificates.configure(
            service,
            cert=cert,
            chain=chain,
            key=key,
            trust=args.trust,
            client=args.profile_cert,
        )
        await stack.enter_async_context(
            device_setup.manage(
                service,
                settings,
                managed=not (args.device_host or args.cert),
                container=args.container,
            )
        )
        if broker_config := os.environ.get("GRIZZLYCLOUD_BOX_MQTT"):
            from . import box_mqtt

            await stack.enter_async_context(box_mqtt.bridge(service, Path(broker_config)))
        app = create_app(service, args.accounts, restart=restart)
        web.register(app)
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
        if (args.web / "index.html").is_file():
            app.mount("/", StaticFiles(directory=args.web, html=True), name="web")
        server = uvicorn.Server(web.config(app, args.container))
        await server.serve()
    return requested


if __name__ == "__main__":
    try:
        asyncio.run(run(arguments()))
    except admin_https.WebConfigError as error:
        raise SystemExit(str(error)) from None
