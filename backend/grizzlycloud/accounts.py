"""Optional local administrator accounts, activated by an explicit private file."""

import argparse
import asyncio
import getpass
import json
import re
import secrets
import tempfile
import time
from collections import deque
from pathlib import Path
from urllib.parse import parse_qs

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from starlette.types import ASGIApp, Receive, Scope, Send

COOKIE = "grizzlycloud_session"
LIFETIME = 12 * 3600
NAME = re.compile(r"[a-zA-Z0-9._-]{1,60}")
HASHER = PasswordHasher()


def _load(path: Path) -> dict[str, str]:
    accounts = json.loads(path.read_bytes())
    if (
        not isinstance(accounts, dict)
        or not accounts
        or not all(
            NAME.fullmatch(name) and isinstance(value, str) and value.startswith("$argon2id$")
            for name, value in accounts.items()
        )
    ):
        raise ValueError("Invalid administrator file")
    return accounts


def edit(path: Path, name: str, password: str | None) -> None:
    if not NAME.fullmatch(name):
        raise ValueError("Use 1–60 letters, digits, dot, underscore or dash")
    accounts = _load(path) if path.exists() else {}
    if password is None:
        if name not in accounts or len(accounts) < 2:
            raise ValueError("Unknown or last administrator")
        del accounts[name]
    else:
        if not 15 <= len(password) <= 256:
            raise ValueError("Use a passphrase containing 15–256 characters")
        accounts[name] = HASHER.hash(password)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        output.write(json.dumps(accounts).encode())
    temp = Path(output.name)
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


class Access:
    def __init__(self, path: Path | None):
        self.accounts = _load(path) if path is not None else {}
        self.sessions: dict[str, tuple[str, float]] = {}
        self.recent: deque[float] = deque()
        self.lock = asyncio.Lock()

    def user(self, request: Request) -> str | None:
        token = request.cookies.get(COOKIE, "")
        value = self.sessions.get(token)
        if value and value[1] > time.monotonic():
            return value[0]
        self.sessions.pop(token, None)
        return None

    def _check(self, name: str, password: str) -> bool:
        stored = self.accounts.get(name, next(iter(self.accounts.values())))
        try:
            return HASHER.verify(stored, password) and name in self.accounts
        except (InvalidHashError, VerificationError):
            return False

    async def login(self, request: Request) -> Response:
        if not self.accounts:
            return RedirectResponse("/", 303)
        length = request.headers.get("content-length", "")
        if not re.fullmatch(r"[0-9]{1,5}", length) or int(length) > 4096:
            return Response(status_code=413)
        if not request.headers.get("content-type", "").startswith(
            "application/x-www-form-urlencoded"
        ):
            return Response(status_code=415)
        try:
            form = parse_qs((await request.body()).decode(), max_num_fields=2, strict_parsing=True)
            name = form["username"][0]
            password = form["password"][0]
        except (KeyError, ValueError):
            return _page(request, 401)
        now = time.monotonic()
        while self.recent and self.recent[0] < now - 60:
            self.recent.popleft()
        if len(self.recent) >= 10:
            return _page(request, 429)
        self.recent.append(now)
        async with self.lock:
            if not await asyncio.to_thread(self._check, name, password):
                return _page(request, 401)
        response = RedirectResponse("/", 303, headers={"Cache-Control": "no-store"})
        self.issue(request, name, response)
        return response

    def issue(self, request: Request, name: str, response: Response) -> None:
        self.sessions.pop(request.cookies.get(COOKIE, ""), None)
        while len(self.sessions) >= 64:
            del self.sessions[next(iter(self.sessions))]
        token = secrets.token_urlsafe(32)
        self.sessions[token] = (name, time.monotonic() + LIFETIME)
        response.set_cookie(
            COOKIE,
            token,
            max_age=LIFETIME,
            httponly=True,
            samesite="strict",
            secure=request.url.scheme == "https",
        )


class _Gate:
    def __init__(self, app: ASGIApp, access: Access):
        self.app = app
        self.access = access

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if self.access.accounts and scope["type"] == "http":
            request = Request(scope)
            path = request.url.path
            if path not in {
                "/login",
                "/api/auth/status",
                "/api/auth/login",
            } and not self.access.user(request):
                response: Response
                if path.startswith("/api/"):
                    response = Response(status_code=401, headers={"Cache-Control": "no-store"})
                else:
                    response = RedirectResponse("/login", 303)
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


def _page(request: Request, status: int = 200) -> HTMLResponse:
    de = request.headers.get("accept-language", "en").lower().startswith("de")
    user, pw, action, error, wait = (
        (
            "Benutzername",
            "Passwort",
            "Anmelden",
            "Anmeldung fehlgeschlagen.",
            "Bitte warte eine Minute.",
        )
        if de
        else ("Username", "Password", "Sign in", "Sign-in failed.", "Try again in one minute.")
    )
    alert = wait if status == 429 else error if status == 401 else ""
    return HTMLResponse(
        f"""<!doctype html>
<html lang="{"de" if de else "en"}"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{action} · GrizzlyCloud</title>
<style>
*{{box-sizing:border-box}} body{{margin:0;display:grid;place-items:center;min-height:100dvh;background:radial-gradient(ellipse at 90% 5%,#092f4a,transparent 58%),radial-gradient(ellipse at 4% 85%,#281435,transparent 50%),#060e1c;color:#f5fbff;font:16px system-ui}}
form{{width:min(90vw,390px);padding:36px 30px;border:1px solid #253951;border-radius:26px;background:#0d192bf7}}
h1{{margin:0 0 32px;letter-spacing:-.05em}} h1 span{{color:#4ce1ff}} label{{display:block;font-weight:600;font-size:.9rem}}
input,button{{width:100%;padding:13px;border-radius:12px;font:inherit}}input{{color:inherit;background:#081324;border:1px solid #3b5068;margin:8px 0 22px}}
input:focus{{outline:2px solid #57e4f8}}button{{background:#52e0fa;border:none;color:#071627;font-weight:700;cursor:pointer}}[role=alert]{{color:#ff95c0}}
</style>
<form method="post" action="/api/auth/login"><h1>Grizzly<span>Cloud</span></h1>
<p role="alert">{alert}</p>
<label>{user}<input name="username" autocomplete="username" required autofocus maxlength="60"></label>
<label>{pw}<input type="password" name="password" autocomplete="current-password" maxlength="256" required></label>
<button>{action}</button></form></html>""",
        status_code=status,
        headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; form-action 'self'",
        },
    )


def install(app: FastAPI, path: Path | None) -> Access:
    access = Access(path)
    app.add_middleware(_Gate, access=access)

    @app.get("/login", include_in_schema=False)
    async def form(request: Request) -> Response:
        if not access.accounts or access.user(request):
            return RedirectResponse("/", 303)
        return _page(request)

    @app.get("/api/auth/status")
    async def status(request: Request) -> dict[str, str | bool | None]:
        return {"enabled": bool(access.accounts), "user": access.user(request)}

    app.add_api_route("/api/auth/login", access.login, methods=["POST"])

    @app.post("/api/auth/logout", status_code=204)
    async def logout(request: Request) -> Response:
        access.sessions.pop(request.cookies.get(COOKIE, ""), None)
        response = Response(status_code=204)
        response.delete_cookie(COOKIE)
        return response

    return access


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Maintain private administrator accounts offline. Restart to apply."
    )
    parser.add_argument("file", type=Path)
    parser.add_argument("command", choices=["set", "remove", "list"])
    parser.add_argument("name", nargs="?")
    args = parser.parse_args()
    if args.command == "list":
        for name in sorted(_load(args.file)):
            print(name)
        return
    if not args.name:
        parser.error("Provide a username")
    password = None
    if args.command == "set":
        password = getpass.getpass("New passphrase: ")
        if password != getpass.getpass("Confirm passphrase: "):
            parser.error("Passphrases do not match")
    edit(args.file, args.name, password)


if __name__ == "__main__":
    main()
