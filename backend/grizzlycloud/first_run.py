"""Stage a new private device authority without replacing credentials or opening a port."""

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel

from . import accounts, authority, certificates
from .service import Service


class State(BaseModel):
    status: str
    password: bool
    fingerprint: str | None = None


def _local(request: Request) -> bool:
    return bool(
        request.client
        and request.client.host in {"127.0.0.1", "::1"}
        and request.url.hostname in {"localhost", "127.0.0.1", "::1"}
        and not any(
            h in request.headers for h in ("forwarded", "x-forwarded-for", "x-forwarded-host")
        )
    )


def public_ca(folder: Path) -> x509.Certificate:
    files = authority.Authority(folder)
    if folder.is_symlink() or files.ca_der.is_symlink():
        raise ValueError
    with files.ca_der.open("rb") as stream:
        raw = stream.read(65537)
    leaf = x509.load_der_x509_certificate(raw)
    if not leaf.extensions.get_extension_for_class(x509.BasicConstraints).value.ca:
        raise ValueError
    return leaf


def install(
    app: FastAPI,
    service: Service,
    access: accounts.Access,
    verify: Callable[[Request], Awaitable[str]],
) -> None:
    folder = service.data_dir / "device-certs"

    def state(request: Request) -> State:
        password = bool(access.accounts)
        result = State(status="unavailable", password=password)
        if folder.is_symlink():
            result.status = "incomplete"
        elif folder.exists():
            try:
                result.fingerprint = public_ca(folder).fingerprint(hashes.SHA256()).hex()
                result.status = "created"
            except (ValueError, OSError, x509.ExtensionNotFound):
                result.status = "incomplete"
        elif password or _local(request):
            current = certificates._snapshots.get(service)
            if not (
                service.boxes.diagnostics.listening
                or (
                    current
                    and (current.configured or current.errors or current.key_check != "absent")
                )
            ):
                result.status = "available"
        return result

    @app.get("/api/setup/authority", tags=["Certificates"])
    async def status(request: Request, response: Response) -> State:
        response.headers["Cache-Control"] = "no-store"
        return state(request)

    @app.post("/api/setup/authority", tags=["Certificates"], status_code=201)
    async def create(request: Request, response: Response) -> State:
        """Create a new set once. Do not select, serve or replace existing credentials."""
        if (
            request.headers.get("origin") != f"{request.url.scheme}://{request.url.netloc}"
            or request.headers.get("content-type", "").split(";")[0] != "application/json"
        ):
            raise HTTPException(403)
        if not access.accounts and not _local(request):
            raise HTTPException(403)
        async with access.lock:
            if access.accounts:
                await verify(request)
            try:
                data = await request.json()
            except ValueError:
                raise HTTPException(400) from None
            if not isinstance(data, dict) or data.get("confirm") != "create-new-ca":
                raise HTTPException(400)
            if state(request).status != "available" or app.state.restarting:
                raise HTTPException(409)
            try:
                await asyncio.to_thread(authority.ensure, folder)
            except (authority.AuthorityError, ValueError, OSError):
                raise HTTPException(409, "Cannot stage a new authority") from None
            await service.record("certificates.created")
            response.headers["Cache-Control"] = "no-store"
            return state(request)

    @app.get("/api/setup/authority/ca.der", tags=["Certificates"])
    async def download() -> Response:
        try:
            leaf = public_ca(folder)
        except (ValueError, OSError, x509.ExtensionNotFound):
            raise HTTPException(404) from None
        return Response(
            leaf.public_bytes(serialization.Encoding.DER),
            media_type="application/pkix-cert",
            headers={
                "Content-Disposition": 'attachment; filename="ca.der"',
                "Cache-Control": "no-store",
            },
        )
