"""Browser setup of the first-generation device port: trusted speakers, address and activation.

Startup options always win. Without them the saved choice is applied on every start.
"""

import asyncio
import base64
import binascii
import errno
import ipaddress
import json
import logging
import os
import socket
import ssl
import tempfile
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from weakref import WeakKeyDictionary

import httpx
from cryptography import x509
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import accounts, authority, certificates, first_run, preferences
from .device_cloud import Cloud
from .service import Service
from .tls import listen, server_context
from .wire import BoxSettings

log = logging.getLogger(__name__)
_LIMIT = 32
_LOOPBACK = {"localhost", "127.0.0.1", "::1"}
_PORT_ERRORS = {
    "port_in_use": {errno.EADDRINUSE, 10048},
    "port_denied": {errno.EACCES, errno.EPERM, 10013},
    "address_unavailable": {errno.EADDRNOTAVAIL, 10049},
}


class _Trusted(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    pem: str

    def leaf(self) -> x509.Certificate:
        return certificates._read(self.pem.encode("ascii"))


class _Saved(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = False
    host: str = ""
    port: int = 443
    boxes: list[_Trusted] = Field(default_factory=list, max_length=_LIMIT)


class Speaker(BaseModel):
    id: str
    name: str
    fingerprint: str
    valid_to: datetime


class SetupState(BaseModel):
    managed: bool
    password: bool
    allowed: bool
    authority: bool
    imported: bool
    enabled: bool
    listening: bool
    host: str
    port: int
    addresses: list[str]
    boxes: list[Speaker]
    error: str | None


class _Command(BaseModel):
    # The administrator password in "current" is verified separately.
    model_config = ConfigDict(extra="ignore", strict=True, str_strip_whitespace=True)


class AddSpeaker(_Command):
    name: str = Field(min_length=1, max_length=80)
    certificate: str = Field(min_length=1, max_length=90_000)


class Adopt(_Command):
    ca: str = Field(min_length=1, max_length=24_000)
    certificate: str = Field(min_length=1, max_length=24_000)
    key: str = Field(min_length=1, max_length=24_000, repr=False)


class RemoveSpeaker(_Command):
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")


class Start(_Command):
    host: str = Field(max_length=45)
    port: int = Field(ge=1, le=65535)


def _addresses() -> list[str]:
    """Local IPv4 candidates. Sends no traffic."""
    found: list[str] = []
    try:
        for entry in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            item = ipaddress.ip_address(entry[4][0])
            if item.is_private and not (item.is_loopback or item.is_link_local):
                found.append(str(item))
    except OSError:
        pass
    return list(dict.fromkeys(found))


def _host(value: str) -> str:
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        raise HTTPException(422, "address_invalid") from None
    if not address.is_private or address.is_multicast:
        raise HTTPException(422, "address_public")
    return str(address)


class DeviceSetup:
    def __init__(self, service: Service, settings: BoxSettings, *, managed: bool, container: bool):
        self.service, self.settings = service, settings
        self.managed, self.container = managed, container
        self.path = service.data_dir / "device-setup.json"
        self.folder = service.data_dir / "device-certs"
        self.lock = asyncio.Lock()
        self.error: str | None = None
        self.readable = True
        self._listener: AbstractAsyncContextManager[asyncio.AbstractServer] | None = None
        self.saved = _Saved()
        try:
            self.saved = _Saved.model_validate_json(self.path.read_bytes())
            for box in self.saved.boxes:
                box.leaf()
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            self.saved = _Saved()
            self.readable = False
            self.error = "settings_unreadable"

    def store(self, saved: _Saved) -> None:
        descriptor, name = tempfile.mkstemp(prefix=".device-setup-", dir=self.path.parent)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as output:
                output.write(saved.model_dump_json(indent=2))
            os.replace(name, self.path)
        except BaseException:
            Path(name).unlink(missing_ok=True)
            raise
        self.saved = saved

    def preview(self) -> None:
        """Expose current policy for profile edits without loading transport credentials."""
        boxes = self.service.boxes
        if boxes.diagnostics.listening:
            # An explicit listener (including TB2) already owns the active policy.
            return
        try:
            Cloud().configure(self.service, preview=True)
        except (OSError, ValueError, RuntimeError, httpx.InvalidURL):
            # A failed reload must not leave the previous permissions in effect.
            boxes.cloud_limits = {}
            boxes.cloud_scope = {}
            boxes.cloud_defaults = {}
            boxes.diagnostics.cloud_enabled = False
            if self.readable:
                self.error = "upstream_config"
            log.warning("Upstream policy unavailable. Check GRIZZLYCLOUD_UPSTREAM_CONFIG.")
        else:
            if self.error == "upstream_config":
                self.error = None

    async def open(self, saved: _Saved) -> None:
        """Start the listener. Raise HTTPException with a stable code if that is impossible."""
        if not saved.boxes:
            raise HTTPException(409, "no_speaker")
        if not self.folder.is_dir():
            raise HTTPException(409, "no_authority")
        try:
            # The folder exists, so this validates the files and never creates new ones.
            files = await asyncio.to_thread(authority.ensure, self.folder)
        except authority.AuthorityError:
            raise HTTPException(409, "authority_incomplete") from None
        with tempfile.TemporaryDirectory(prefix="grizzlycloud-trust-") as work:
            trust = Path(work) / "speakers.pem"
            trust.write_text("\n".join(box.pem.strip() for box in saved.boxes), "ascii")
            context = server_context(files.cert, files.key, trust, files.ca)
            listener = listen(self.service, context, saved.host, saved.port, self.settings)
            try:
                await listener.__aenter__()
            except (ValueError, TypeError, UnsupportedAlgorithm, httpx.InvalidURL):
                # The device app loads the private route files before binding the socket.
                if not os.environ.get("GRIZZLYCLOUD_UPSTREAM_CONFIG"):
                    raise
                raise HTTPException(409, "upstream_config") from None
            except OSError as error:
                if os.environ.get("GRIZZLYCLOUD_UPSTREAM_CONFIG") and (
                    error.filename or isinstance(error, ssl.SSLError)
                ):
                    raise HTTPException(409, "upstream_config") from None
                codes = {error.errno, getattr(error, "winerror", None)}
                reason = next((k for k, v in _PORT_ERRORS.items() if v & codes), "port_failed")
                raise HTTPException(409, reason) from None
            self._listener = listener
            certificates.configure(
                self.service, cert=files.cert, key=files.key, chain=files.ca, trust=trust
            )
        preferences.set_device_port(self.service, saved.port)
        self.error = None

    async def close(self) -> None:
        listener, self._listener = self._listener, None
        if listener is not None:
            await listener.__aexit__(None, None, None)
            preferences.set_device_port(self.service, None)
            info = self.service.boxes.diagnostics
            info.listening = info.tb2_port is not None
            if not info.listening:
                info.cloud_enabled = False

    async def resume(self) -> None:
        """Apply the saved choice. A failure is reported in the UI and never stops the app."""
        if not self.managed or not self.saved.enabled:
            self.preview()
            return
        try:
            await self.open(self.saved)
        except HTTPException as error:
            self.preview()
            self.error = str(error.detail)
            log.warning("Device port not started: %s", self.error)

    async def change(self, saved: _Saved) -> None:
        """Open first, save after success. Return to the previous listener on failure."""
        previous = self.saved
        running = self._listener is not None
        await self.close()
        try:
            if saved.enabled:
                await self.open(saved)
            else:
                self.error = None
                self.preview()
            await asyncio.to_thread(self.store, saved)
        except BaseException:
            await self.close()
            if running:
                self.saved = previous
                await self.resume()
            else:
                # The upstream may have loaded successfully before a failed socket bind.
                self.preview()
            raise


_active: WeakKeyDictionary[Service, DeviceSetup] = WeakKeyDictionary()


@asynccontextmanager
async def manage(
    service: Service, settings: BoxSettings, *, managed: bool, container: bool
) -> AsyncIterator[DeviceSetup]:
    setup = DeviceSetup(service, settings, managed=managed, container=container)
    _active[service] = setup
    try:
        await setup.resume()
        yield setup
    finally:
        _active.pop(service, None)
        await setup.close()


def install(
    app: FastAPI,
    service: Service,
    access: accounts.Access,
    verify: Callable[[Request], Awaitable[str]],
) -> None:
    if service not in _active:
        # Without the startup code there is nobody to close a listener on shutdown.
        _active[service] = DeviceSetup(
            service, service.boxes.defaults, managed=False, container=False
        )
    setup = _active[service]

    def speaker(box: _Trusted) -> Speaker:
        leaf = box.leaf()
        mark = certificates._sha(leaf)
        return Speaker(
            id="Box-" + mark[:12],
            name=box.name,
            fingerprint=mark,
            valid_to=leaf.not_valid_after_utc,
        )

    def state(request: Request) -> SetupState:
        found = ["0.0.0.0"] if setup.container else _addresses()
        saved = setup.saved
        return SetupState(
            managed=setup.managed,
            password=bool(access.accounts),
            allowed=bool(access.accounts) or first_run._local(request),
            authority=setup.folder.is_dir(),
            imported=authority.Authority(setup.folder).marker.is_file(),
            enabled=saved.enabled,
            listening=service.boxes.diagnostics.port is not None,
            host=saved.host or (found[0] if found else ""),
            port=saved.port,
            addresses=found,
            boxes=[speaker(box) for box in saved.boxes],
            error=setup.error,
        )

    async def command[T: _Command](request: Request, model: type[T]) -> T:
        """Same rules as creating the CA: matching origin, then password or direct loopback."""
        if (
            request.headers.get("origin") != f"{request.url.scheme}://{request.url.netloc}"
            or request.headers.get("content-type", "").split(";")[0] != "application/json"
        ):
            raise HTTPException(403)
        if access.accounts:
            await verify(request)
        elif not first_run._local(request):
            raise HTTPException(403)
        if not setup.managed:
            raise HTTPException(409, "startup_options")
        if not setup.readable:
            raise HTTPException(409, "settings_unreadable")
        if app.state.restarting:
            raise HTTPException(409, "restarting")
        try:
            return model.model_validate(await request.json())
        except ValidationError:
            raise HTTPException(422, "invalid") from None
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise HTTPException(400) from None

    @app.get("/api/setup/device", tags=["Certificates"])
    async def status(request: Request, response: Response) -> SetupState:
        response.headers["Cache-Control"] = "no-store"
        return state(request)

    @app.post("/api/setup/device/authority", tags=["Certificates"], status_code=201)
    async def adopt(request: Request, response: Response) -> SetupState:
        """Store existing certificates once, each sent as Base64 of a PEM or DER file."""
        # The body holds a private key. Refuse to have it sent in clear text over the network.
        if request.url.scheme != "https" and request.url.hostname not in _LOOPBACK:
            raise HTTPException(403, "import_insecure")
        async with access.lock, setup.lock:
            body = await command(request, Adopt)
            try:
                ca, cert, key = (
                    base64.b64decode(item, validate=True)
                    for item in (body.ca, body.certificate, body.key)
                )
            except binascii.Error:
                raise HTTPException(422, "invalid") from None
            try:
                await asyncio.to_thread(authority.adopt, setup.folder, ca=ca, cert=cert, key=key)
            except authority.ImportRejected as error:
                code = str(error)
                raise HTTPException(409 if code == "import_exists" else 422, code) from None
            except (authority.AuthorityError, OSError):
                raise HTTPException(409, "import_failed") from None
            await service.record("certificates.imported")
            response.headers["Cache-Control"] = "no-store"
            return state(request)

    @app.post("/api/setup/device/speakers", tags=["Certificates"])
    async def add(request: Request) -> SetupState:
        """Trust one public speaker certificate, sent as Base64 of a PEM or DER file."""
        async with access.lock, setup.lock:
            body = await command(request, AddSpeaker)
            try:
                leaf = certificates._read(base64.b64decode(body.certificate, validate=True))
                usable = certificates._client(leaf)
            except (binascii.Error, *certificates._INVALID):
                raise HTTPException(422, "certificate_invalid") from None
            if not usable:
                raise HTTPException(422, "certificate_not_speaker")
            if not leaf.not_valid_before_utc <= datetime.now(UTC) <= leaf.not_valid_after_utc:
                raise HTTPException(422, "certificate_expired")
            saved = setup.saved.model_copy(deep=True)
            pem = leaf.public_bytes(serialization.Encoding.PEM)
            if any(box.leaf() == leaf for box in saved.boxes):
                raise HTTPException(409, "speaker_known")
            if len(saved.boxes) >= _LIMIT:
                raise HTTPException(409, "speaker_limit")
            saved.boxes.append(_Trusted(name=body.name, pem=pem.decode("ascii")))
            await setup.change(saved)
            with tempfile.TemporaryDirectory(prefix="grizzlycloud-public-") as work:
                public = Path(work) / "speaker.pem"
                public.write_bytes(pem)
                await service.boxes.provision(service, public, body.name, service.boxes.defaults)
            await service.record("certificates.speaker_trusted")
            return state(request)

    @app.post("/api/setup/device/speakers/remove", tags=["Certificates"])
    async def remove(request: Request) -> SetupState:
        """Withdraw trust. The profile and its settings stay. The last speaker stops the port."""
        async with access.lock, setup.lock:
            body = await command(request, RemoveSpeaker)
            saved = setup.saved.model_copy(deep=True)
            saved.boxes = [
                box for box in saved.boxes if certificates._sha(box.leaf()) != body.fingerprint
            ]
            if len(saved.boxes) == len(setup.saved.boxes):
                raise HTTPException(404)
            saved.enabled = saved.enabled and bool(saved.boxes)
            await setup.change(saved)
            await service.record("certificates.speaker_removed")
            return state(request)

    @app.post("/api/setup/device/start", tags=["Certificates"])
    async def start(request: Request) -> SetupState:
        """Open the device port now and on every later start."""
        async with access.lock, setup.lock:
            body = await command(request, Start)
            saved = setup.saved.model_copy(
                update={"enabled": True, "host": _host(body.host), "port": body.port}, deep=True
            )
            await setup.change(saved)
            await service.record("device.port_opened")
            return state(request)

    @app.post("/api/setup/device/stop", tags=["Certificates"])
    async def stop(request: Request) -> SetupState:
        async with access.lock, setup.lock:
            await command(request, _Command)
            await setup.change(setup.saved.model_copy(update={"enabled": False}, deep=True))
            await service.record("device.port_closed")
            return state(request)
