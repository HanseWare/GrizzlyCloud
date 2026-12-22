"""Opt-in request checks for the administration server only."""

import asyncio
import logging
import os
import re
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.types import ASGIApp, Receive, Scope, Send

_DOMAIN = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_CRAWLER = re.compile(r"(?:bot|crawler|spider|slurp)(?:\b|[_-])", re.IGNORECASE)
_LOG = logging.getLogger(__name__)


class Rules(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    warn_access: bool = False
    lock_access: bool = False
    https_only: bool = False
    on_blacklist_domain: bool = False
    on_crawler: bool = False
    on_robots_txt: bool = False
    domains: list[str] = Field(default_factory=list, max_length=48)

    @model_validator(mode="after")
    def validate_domains(self) -> "Rules":
        normalized = []
        for value in self.domains:
            name = value.strip().lower().removesuffix(".")
            labels = name.split(".")
            if (
                len(name) > 253
                or len(labels) < 2
                or labels[-1] == "localhost"
                or labels[-1].isdigit()
                or not all(_DOMAIN.fullmatch(label) for label in labels)
            ):
                raise ValueError("Expected a DNS domain")
            if name not in normalized:
                normalized.append(name)
        self.domains = normalized
        if self.on_blacklist_domain and not normalized:
            raise ValueError("Provide at least one domain")
        return self

    def listed(self, request: Request) -> bool:
        for header in ("host", "origin", "referer"):
            for value in request.headers.getlist(header):
                try:
                    host = urlsplit("//" + value if header == "host" else value).hostname
                except ValueError:
                    continue
                if host:
                    name = host.lower().rstrip(".")
                    if any(name == entry or name.endswith("." + entry) for entry in self.domains):
                        return True
        return False

    def match(self, request: Request) -> str | None:
        if self.https_only and request.scope.get("scheme") != "https":
            return "http"
        if not (self.warn_access or self.lock_access):
            return None
        if self.on_robots_txt and request.scope["path"].casefold() == "/robots.txt":
            return "robots"
        if self.on_blacklist_domain and self.listed(request):
            return "domain"
        if self.on_crawler and any(
            _CRAWLER.search(v) for v in request.headers.getlist("user-agent")
        ):
            return "crawler"
        return None


class View(BaseModel):
    settings: Rules
    https: bool
    warnings: int = 0
    blocked: int = 0
    last_reason: str | None = None
    last_at: datetime | None = None


def _save(path: Path, rules: Rules) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(rules.model_dump_json().encode())
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            temp.replace(path)
        finally:
            handle.close()
            temp.unlink(missing_ok=True)


class Policy:
    def __init__(self, path: Path):
        self.path = path
        self.lock = asyncio.Lock()
        self.status = View(settings=Rules(), https=False)
        self.last_notice = -60.0
        self.invalid = False
        try:
            self.status.settings = Rules.model_validate_json(path.read_bytes())
        except FileNotFoundError:
            pass
        except (ValueError, OSError):
            self.invalid = True
            _LOG.error("Cannot load admin-access.json. Administration is unavailable.")

    def reject(self, request: Request) -> bool:
        status = self.status
        rules = status.settings
        reason = rules.match(request)
        if not reason:
            return False
        denied = reason == "http" or rules.lock_access
        if denied:
            status.blocked += 1
        if rules.warn_access:
            status.warnings += 1
            status.last_reason = reason
            status.last_at = datetime.now(UTC)
            now = time.monotonic()
            if now - self.last_notice >= 60:
                self.last_notice = now
                _LOG.warning("Administration request matched rule %s", reason)
        return denied


class _Filter:
    def __init__(self, app: ASGIApp, policy: Policy):
        self.app = app
        self.policy = policy

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and (self.policy.invalid or self.policy.reject(Request(scope))):
            response = Response(
                status_code=503 if self.policy.invalid else 403,
                headers={"Cache-Control": "no-store"},
            )
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


def install(app: FastAPI, data_dir: Path) -> None:
    policy = Policy(data_dir / "admin-access.json")
    app.add_middleware(_Filter, policy=policy)

    @app.get("/api/system/admin-access", tags=["Administration"])
    async def view(request: Request, response: Response) -> View:
        response.headers["Cache-Control"] = "no-store"
        return policy.status.model_copy(update={"https": request.scope.get("scheme") == "https"})

    @app.put(
        "/api/system/admin-access",
        tags=["Administration"],
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {"application/json": {"schema": Rules.model_json_schema()}},
            }
        },
    )
    async def change(request: Request, response: Response) -> View:
        if request.headers.get("content-type", "").split(";")[0] != "application/json":
            raise HTTPException(415)
        data = bytearray()
        async for part in request.stream():
            if len(data) + len(part) > 16384:
                raise HTTPException(413)
            data.extend(part)
        try:
            rules = Rules.model_validate_json(data)
        except ValueError:
            raise HTTPException(422, "Invalid access rules") from None
        async with policy.lock:
            if rules.https_only and request.scope.get("scheme") != "https":
                raise HTTPException(409, "Enable only from an HTTPS session")
            if rules.lock_access and rules.match(request):
                raise HTTPException(409, "Rules would reject this administrator")
            try:
                await asyncio.to_thread(_save, policy.path, rules)
            except OSError:
                raise HTTPException(503, "Cannot store access rules") from None
            policy.status.settings = rules
        return await view(request, response)
