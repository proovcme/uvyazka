"""Read-only Yandex Disk MCP adapter. Original bytes are parsed only in memory."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, closing
import hashlib
import io
from itertools import islice
import json
import os
from pathlib import Path, PurePosixPath
import re
import time
import tomllib
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, build_opener

from .readers import MAX_EXPANDED_BYTES, SUPPORTED, iter_blocks, revision_for

ENDPOINT_HOST = "mcp.360.yandex.net"
DOWNLOAD_DOMAINS = ("disk.yandex.ru", "disk.yandex.net", "storage.yandex.net")
TEXT_BUDGET = 12000


class DiskError(ValueError):
    pass


def _https_host(url: str) -> str:
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.username or parsed.password or parsed.port not in (None, 443):
        raise DiskError("Yandex Disk requires an HTTPS URL without embedded credentials.")
    return parsed.hostname or ""


def _connection_settings() -> tuple[str, dict[str, str]]:
    config = os.environ.get("UVYAZKA_YANDEX_MCP_CONFIG")
    if not config:
        raise DiskError("Set UVYAZKA_YANDEX_MCP_CONFIG to the client TOML with the Yandex Disk MCP connection.")
    try:
        with Path(config).open("rb") as stream:
            server = tomllib.load(stream)["mcp_servers"]["yandex_disk"]
        url = server["url"]
        headers = server.get("http_headers", {}).copy()
        for header, variable in server.get("env_http_headers", {}).items():
            headers[header] = os.environ[variable]
        if token_env := server.get("bearer_token_env_var"):
            headers["Authorization"] = "Bearer " + os.environ[token_env]
        if _https_host(url) != ENDPOINT_HOST:
            raise DiskError("Expected the official Yandex 360 MCP endpoint.")
        if not any(key.lower() == "authorization" and value for key, value in headers.items()):
            raise DiskError("The Yandex Disk MCP connection requires authorization.")
        return url, headers
    except DiskError:
        raise
    except (OSError, KeyError, ValueError, TypeError, AttributeError):
        raise DiskError("Could not read the Yandex Disk MCP connection from the client TOML.") from None


@asynccontextmanager
async def _disk_session():
    import httpx
    from mcp import ClientSession
    from mcp.client.streamable_http import streamablehttp_client

    url, headers = _connection_settings()
    try:
        async with asyncio.timeout(45):
            async with streamablehttp_client(url, headers=headers, timeout=30, sse_read_timeout=30) as (receive, send, _):
                async with ClientSession(receive, send) as session:
                    await session.initialize()
                    yield session
    except ExceptionGroup as exc:
        errors = exc.subgroup(DiskError)
        if errors is not None:
            while isinstance(errors, ExceptionGroup):
                errors = errors.exceptions[0]
            raise errors from None
        raise DiskError("Yandex Disk MCP did not complete the request. Check the connection and permissions.") from None
    except (TimeoutError, httpx.HTTPError):
        raise DiskError("Yandex Disk MCP did not complete the request. Check the connection and permissions.") from None


async def _call(session, tool: str, arguments: dict) -> dict:
    response = await session.call_tool(tool, arguments)
    try:
        payload = response.structuredContent
        if payload is None:
            payload = json.loads(next(block.text for block in response.content if block.type == "text"))
    except (StopIteration, ValueError):
        raise DiskError("Yandex Disk MCP returned no readable result.") from None
    if not isinstance(payload, dict):
        raise DiskError("Yandex Disk MCP returned an unexpected result.")
    error = payload.get("error")
    if response.isError or error:
        code = error.get("code") if isinstance(error, dict) else None
        detail = f" ({code})" if isinstance(code, str) and re.fullmatch(r"[a-z0-9_]{1,60}", code) else ""
        raise DiskError(f"Yandex Disk MCP rejected the request{detail}.")
    return payload


def _disk_path(path: str) -> str:
    if not path.startswith("disk:/") or "\\" in path or any(ord(char) < 32 for char in path):
        raise DiskError("Use a Yandex Disk path such as disk:/Project/report.pdf.")
    if path == "disk:/":
        return path
    path = path.removesuffix("/")
    if any(part in {"", ".", ".."} for part in path[6:].split("/")):
        raise DiskError("Use a full Yandex Disk path without relative segments.")
    return path


def _metadata(item: dict) -> dict:
    fields = ("path", "name", "type", "size", "sha256", "revision", "modified", "resource_id")
    return {key: item[key] for key in fields if key in item}


async def list_folder(path: str | None = None, limit: int = 20, cursor: str | None = None) -> dict:
    """Return one page of private Disk metadata. Signed URLs never enter the result."""
    if cursor:
        if path is not None:
            raise DiskError("For the next page, send only the cursor.")
        arguments = {"cursor": cursor}
    else:
        if not 1 <= limit <= 50:
            raise DiskError("Choose a page size from 1 to 50.")
        arguments = {"path": _disk_path(path or "disk:/"), "limit": limit}
    async with _disk_session() as session:
        payload = await _call(session, "disk.get_item", arguments)
    folder = payload.get("_embedded")
    if payload.get("type") != "dir" or not isinstance(folder, dict):
        raise DiskError("Choose a folder for listing.")
    return {
        "folder": _metadata(payload),
        "items": [_metadata(item) for item in folder.get("items", [])],
        "total": folder.get("total"),
        "next_cursor": folder.get("next_cursor"),
    }


class _ManualRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _read_bytes(url: str, size: int) -> io.BytesIO:
    # Do not let the MCP transport's HTTP logging print signed file URLs. The
    # downloader has neither the MCP authorization header nor automatic redirects.
    opener = build_opener(_ManualRedirect)
    deadline = time.monotonic() + 120
    for _ in range(5):
        host = _https_host(url)
        if not any(host == domain or host.endswith("." + domain) for domain in DOWNLOAD_DOMAINS):
            raise DiskError("The file URL points outside the Yandex Disk download service.")
        try:
            response = opener.open(url, timeout=30)
        except HTTPError as exc:
            with exc:
                location = exc.headers.get("Location")
                if exc.code in {301, 302, 303, 307, 308} and location:
                    url = urljoin(url, location)
                    continue
                raise DiskError(f"Yandex Disk file read failed (HTTP {exc.code}).") from None
        except (URLError, OSError):
            raise DiskError("Could not connect to the Yandex Disk file service.") from None
        with response:
            if response.status != 200:
                raise DiskError(f"Yandex Disk file read failed (HTTP {response.status}).")
            buffer = io.BytesIO()
            try:
                while chunk := response.read(65536):
                    if time.monotonic() > deadline:
                        raise DiskError("Timed out reading the Yandex Disk file.")
                    if buffer.tell() + len(chunk) > size:
                        raise DiskError("File changed during the read or exceeded its reported size.")
                    buffer.write(chunk)
            except OSError:
                raise DiskError("Could not read the original from Yandex Disk.") from None
            if buffer.tell() != size:
                raise DiskError("Bytes received differ from the size reported by Yandex Disk.")
            buffer.seek(0)
            return buffer
    raise DiskError("Too many redirects from Yandex Disk.")


def _excerpt(data: io.BytesIO, suffix: str, offset: int, limit: int, text_offset: int) -> dict:
    entries = []
    remaining = TEXT_BUDGET
    continuation = None
    with closing(iter_blocks(data, suffix)) as blocks:
        for index, block in enumerate(islice(blocks, offset, offset + limit + 1), offset):
            start = text_offset if index == offset else 0
            text = block["text"]
            if start > len(text):
                raise DiskError("The text offset is outside the selected evidence block.")
            if index == offset + limit or remaining == 0:
                continuation = {"offset": index, "text_offset": start}
                break
            fragment = text[start:start + remaining]
            remaining -= len(fragment)
            locator = {key: value for key, value in block["locator"].items() if key != "cells"}
            item = {"offset": index, "text_offset": start, "locator": locator, "text": fragment}
            if suffix == ".pdf" and not text.strip():
                item["status"] = "no_text_layer_ocr_or_visual_read_required"
            entries.append(item)
            if start + len(fragment) < len(text):
                continuation = {"offset": index, "text_offset": start + len(fragment)}
                break
    if not entries and text_offset:
        raise DiskError("The selected evidence block does not exist.")
    return {"blocks": entries, "next": continuation}


def _read_verified_excerpt(
    url: str, size: int, sha256: str, suffix: str, offset: int, limit: int, text_offset: int,
) -> dict:
    with _read_bytes(url, size) as data:
        if hashlib.sha256(data.getbuffer()).hexdigest() != sha256:
            raise DiskError("The file contents differ from the SHA-256 reported by Yandex Disk.")
        return _excerpt(data, suffix, offset, limit, text_offset)


async def read_file(
    path: str, expected_sha256: str | None = None, offset: int = 0, limit: int = 20, text_offset: int = 0,
) -> dict:
    """Resolve the current version, verify its bytes, then read bounded literal evidence."""
    path = _disk_path(path)
    suffix = PurePosixPath(path).suffix.lower()
    if suffix not in SUPPORTED:
        raise DiskError(f"This format has no cloud text reader ({suffix or 'no extension'}).")
    if not 0 <= offset <= 20000 or not 1 <= limit <= 40 or text_offset < 0:
        raise DiskError("Choose a valid block offset, text offset and a limit from 1 to 40.")
    if expected_sha256 is not None and not re.fullmatch(r"[a-fA-F0-9]{64}", expected_sha256):
        raise DiskError("Choose a valid SHA-256.")
    async with _disk_session() as session:
        item = await _call(session, "disk.get_item", {"path": path, "limit": 1})
        sha256, size = item.get("sha256"), item.get("size")
        if item.get("type") != "file" or not isinstance(sha256, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", sha256):
            raise DiskError("The file is missing or Yandex Disk did not provide its SHA-256.")
        sha256 = sha256.lower()
        if expected_sha256 and expected_sha256.lower() != sha256:
            raise DiskError("The original changed since the selected version was listed or read.")
        if type(size) is not int or not 0 <= size <= MAX_EXPANDED_BYTES:
            raise DiskError("The file exceeds the 64 MiB limit or has no verifiable size.")
        link = await _call(session, "disk.get_download_url", {"path": path})
    if not isinstance(link.get("href"), str) or link.get("method") != "GET" or link.get("templated"):
        raise DiskError("Yandex Disk did not return a usable temporary file URL.")
    evidence = await asyncio.to_thread(
        _read_verified_excerpt, link["href"], size, sha256, suffix, offset, limit, text_offset,
    )
    if evidence["next"] is not None:
        evidence["next"]["expected_sha256"] = sha256
    return {"source": _metadata(item), "parser_revision": revision_for(suffix), **evidence}


def register_tools(mcp):
    read_only = {"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True}

    @mcp.tool(annotations=read_only)
    async def list_yandex_disk_folder(path: str | None = None, limit: int = 20, cursor: str | None = None) -> dict:
        """List a folder using the configured Yandex Disk MCP. Example: disk:/Project.
        For more items, send only the returned next_cursor as cursor. Metadata only.
        """
        return await list_folder(path, limit, cursor)

    @mcp.tool(annotations=read_only)
    async def read_yandex_disk_file(
        path: str, expected_sha256: str | None = None,
        offset: int = 0, limit: int = 20, text_offset: int = 0,
    ) -> dict:
        """Read a PDF, DOCX, XLSX/XLSM/XLS, CSV/TSV or TXT/Markdown file directly from Yandex Disk.
        The file is opened in memory and verified against the Disk SHA-256. No disk copy is saved.
        Combine the same path with next for further excerpts of the exact version. Use the
        returned source and locators as citations. PDF OCR and Office formula execution are absent.
        """
        return await read_file(path, expected_sha256, offset, limit, text_offset)
