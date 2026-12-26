"""The browser entry point of the existing /connect directory.

No engine, credentials, or user content live here. PhoneLink uses the normal
room registration, backplane, admission limits, and opaque encrypted routing.
"""

import gzip
import hashlib
import mimetypes
import os
from functools import lru_cache
from pathlib import Path

from aiohttp import web

PHONE_ROOT = "/relay/v1/phone"
PHONE_PROTOCOL = "kollab-phonelink/1"


def _file_below(root: Path, name: str) -> Path | None:
    """The file ``name`` names below ``root``, or None (#980).

    None for text that leaves ``root`` (``..``, an absolute path, a symlink that points out), a NUL byte, a folder
    and a path with nothing there. Same check as ``kollabor_webui.server._safe_asset``, kept here because the relay
    build ships ``plugins/hub`` from an allowlist, without the web UI package;
    ``tests/unit/test_contained_paths.py`` holds both to one contract.
    """
    if not name or "\0" in name:
        return None
    base = os.path.join(os.path.realpath(root), "")
    candidate = os.path.realpath(os.path.join(base, name))
    if not candidate.startswith(base):
        return None
    return Path(candidate) if os.path.isfile(candidate) else None


_static_root: Path | None = None


def static_directory() -> Path | None:
    global _static_root
    if _static_root is not None:
        return _static_root
    # A headless service artifact carries the same built app, under this path.
    bundled = Path(__file__).with_name("phone_static")
    if (bundled / "index.html").is_file():
        _static_root = bundled
        return bundled
    # Only the small loader lives here. The phone app itself is served by the
    # user's computer over the encrypted session and checked against its signature.
    try:
        from kollabor_webui.server import _assistant_static_dir

        root = _assistant_static_dir()
    except ImportError:
        return None
    loader = root / "phonelink" / "loader" if root else None
    if loader and (loader / "index.html").is_file():
        _static_root = loader
    return _static_root


async def phone_capabilities(request: web.Request) -> web.Response:
    if request.query_string:
        raise web.HTTPBadRequest()
    state = request.app["relay_state"]
    return web.json_response(
        {
            "protocol": PHONE_PROTOCOL,
            "ready": state.ready and static_directory() is not None,
            "push": state.push_sender.platforms,
        },
        headers={"Access-Control-Allow-Origin": "*", "Cache-Control": "no-store"},
    )


async def phone_socket(request: web.Request) -> web.StreamResponse:
    from .relay_service import websocket_handler

    return await websocket_handler(request, phone=True)


@lru_cache(maxsize=128)
def _asset_bytes(content: bytes) -> tuple[bytes, bytes, str]:
    return (
        content,
        gzip.compress(content, compresslevel=6, mtime=0),
        hashlib.sha256(content).hexdigest(),
    )


def _encoding(header: str, has_brotli: bool) -> str | None:
    qualities: dict[str, float] = {}
    for part in header.split(","):
        fields = part.strip().lower().split(";")
        name = fields[0].strip()
        if not name:
            continue
        quality = 1.0
        for field in fields[1:]:
            key, sep, value = field.strip().partition("=")
            if key == "q":
                try:
                    quality = float(value) if sep else 0.0
                    if not 0 <= quality <= 1:
                        quality = 0.0
                except ValueError:
                    quality = 0.0
        qualities[name] = quality
    wildcard = qualities.get("*", 0.0)
    candidates = [(qualities.get("gzip", wildcard), "gzip")]
    if has_brotli:
        candidates.append((qualities.get("br", wildcard), "br"))
    quality, encoding = max(candidates, key=lambda item: (item[0], item[1] == "br"))
    return encoding if quality > 0 else None


async def phone_page(request: web.Request) -> web.StreamResponse:
    root = static_directory()
    if root is None:
        raise web.HTTPServiceUnavailable(
            text="This directory needs the PhoneLink browser bundle."
        )
    asset = request.match_info.get("asset", "") or "index.html"
    if asset == "learn":
        asset = "index.html"
    candidate = _file_below(root, asset)
    if candidate is None:
        raise web.HTTPNotFound()
    stat = candidate.stat()
    content, compressed, digest = _asset_bytes(candidate.read_bytes())
    revision = request.query.get("rev", "")
    immutable = revision in (digest, digest[:16]) and asset != "index.html"
    headers = {
        "Cache-Control": (
            "no-store"
            if asset == "index.html"
            else (
                "public, max-age=31536000, immutable"
                if immutable
                else "public, max-age=3600"
            )
        ),
        "ETag": f'W/"{digest}"',
        "Vary": "Accept-Encoding",
        "Cross-Origin-Opener-Policy": "same-origin",
        "Cross-Origin-Resource-Policy": "same-origin",
        "Permissions-Policy": "camera=(self), microphone=(self), geolocation=()",
        "Referrer-Policy": "no-referrer",
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Content-Security-Policy": (
            "default-src 'self'; script-src 'self' blob: 'wasm-unsafe-eval'; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
            "font-src 'self' data:; connect-src 'self'; worker-src 'self' blob:; "
            "frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'"
        ),
    }
    tags = request.if_none_match
    if tags and any(tag.value in (digest, "*") for tag in tags):
        return web.Response(status=304, headers=headers)
    brotli_path = _file_below(root, asset + ".br")
    if brotli_path is not None and brotli_path.stat().st_mtime_ns < stat.st_mtime_ns:
        brotli_path = None
    brotli_digest_path = _file_below(root, asset + ".br.sha256")
    if brotli_path is not None:
        try:
            brotli_matches = (
                brotli_digest_path is not None
                and brotli_digest_path.read_text().strip() == digest
            )
        except (OSError, UnicodeError):
            brotli_matches = False
        if not brotli_matches:
            brotli_path = None
    encoding = _encoding(
        request.headers.get("Accept-Encoding", ""), brotli_path is not None
    )
    if encoding == "br":
        content = _asset_bytes(brotli_path.read_bytes())[0]
    elif encoding == "gzip":
        content = compressed
    if encoding:
        headers["Content-Encoding"] = encoding
    content_type = mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
    return web.Response(body=content, headers=headers, content_type=content_type)


async def phone_redirect(_request: web.Request) -> web.Response:
    raise web.HTTPPermanentRedirect(PHONE_ROOT + "/")


def install_phone_portal(app: web.Application) -> None:
    app.router.add_get(PHONE_ROOT + "/status", phone_capabilities)
    app.router.add_get(PHONE_ROOT + "/ws", phone_socket)
    app.router.add_get(PHONE_ROOT, phone_redirect)
    app.router.add_get(PHONE_ROOT + "/{asset:.*}", phone_page)
