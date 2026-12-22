"""Public catalogs and public cover images only. No cookies, proxies or redirects."""

import asyncio
import re
import socket

import aiohttp

from .figures_catalog import MAX_IMPORT
from .media_catalog import MAX_COVER, normalize_image
from .media_radio import PublicResolver, station


class DownloadError(Exception):
    pass


def source_url(value: str) -> str:
    url = station(value)
    if url.query_string:
        raise ValueError("Use a public HTTPS JSON file without credentials or query strings")
    return str(url)


def _connector() -> aiohttp.TCPConnector:
    return aiohttp.TCPConnector(
        resolver=PublicResolver(), use_dns_cache=False, family=socket.AF_INET, limit=1
    )


async def _download(
    url: str, *, image: bool, etag: str | None = None
) -> tuple[bytes | None, str | None]:
    maximum = MAX_COVER if image else MAX_IMPORT
    kinds = (
        {"image/png", "image/jpeg", "image/webp"}
        if image
        else {"application/json", "text/json", "text/plain", "application/octet-stream"}
    )
    headers = {"Accept": ", ".join(sorted(kinds)), "Accept-Encoding": "identity"}
    if etag and re.fullmatch(r"[ -~]{1,256}", etag):
        headers["If-None-Match"] = etag
    try:
        target = station(url)
        timeout = aiohttp.ClientTimeout(total=15 if image else 60, connect=8, sock_read=10)
        async with (
            aiohttp.ClientSession(
                connector=_connector(),
                timeout=timeout,
                trust_env=False,
                auto_decompress=False,
                cookie_jar=aiohttp.DummyCookieJar(),
            ) as client,
            client.get(target, headers=headers, allow_redirects=False) as response,
        ):
            if response.status == 304 and "If-None-Match" in headers:
                return None, etag
            if (
                response.status != 200
                or response.content_type not in kinds
                or response.headers.get("Content-Encoding", "identity") != "identity"
            ):
                raise DownloadError("Expected a direct HTTPS file of the requested type")
            if response.content_length and response.content_length > maximum:
                raise DownloadError("Remote file exceeds the download limit")
            raw = bytearray()
            async for data in response.content.iter_chunked(65536):
                if len(raw) + len(data) > maximum:
                    raise DownloadError("Remote file exceeds the download limit")
                raw.extend(data)
            return bytes(raw), response.headers.get("ETag")
    except (OSError, ValueError, TimeoutError, aiohttp.ClientError) as exc:
        raise DownloadError("The public HTTPS source is unavailable") from exc


async def fetch_json(url: str, etag: str | None) -> tuple[bytes | None, str | None]:
    return await _download(source_url(url), image=False, etag=etag)


async def fetch_cover(url: str) -> bytes:
    data, _ = await _download(url, image=True)
    if not data:
        raise DownloadError("Missing cover image")
    try:
        return await asyncio.to_thread(normalize_image, data, figure=True)
    except ValueError as exc:
        raise DownloadError("Invalid catalog image") from exc
