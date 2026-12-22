"""FastAPI server for serving the Kollab UI."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import ipaddress
import logging
import mimetypes
import os
import posixpath
import re
from collections.abc import Mapping, Sequence
from contextlib import asynccontextmanager
from email.utils import formatdate
from pathlib import Path

import anyio
import httpx
from fastapi import FastAPI, Request  # type: ignore[import-not-found]
from fastapi.openapi.utils import get_openapi  # type: ignore[import-not-found]
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse  # type: ignore[import-not-found]
from starlette.background import BackgroundTask
from starlette.middleware.gzip import GZipMiddleware

from .network_security import (
    allowed_hostnames,
    client_in_networks,
    configured_bind_hosts,
    has_forwarded_client_headers,
    host_is_allowed,
    interface_networks_for_hosts,
    is_forwarded_client_header,
    request_origin_is_safe,
    validate_bind_hosts,
)

PACKAGE_DIR = Path(__file__).resolve().parent
STATIC_DIR = PACKAGE_DIR / "static"
ASSISTANT_STATIC_DIR = STATIC_DIR / "assistant"
# In an editable/source checkout the generated Vite output lives beside the
# Python package.  The build hook copies this directory into the wheel at
# package time, so installed applications never need the repository checkout.
SOURCE_ASSISTANT_STATIC_DIR = PACKAGE_DIR.parents[1] / "frontend" / "dist"
LEGACY_STATIC_DIR = STATIC_DIR
# Headers that belong to one connection (RFC 9110 7.6.1), or that the proxy's
# own client and server set again.
_HOP_BY_HOP = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te",
    "trailer", "transfer-encoding", "upgrade", "host", "content-length", "date", "server",
}
logger = logging.getLogger(__name__)
# The build writes exactly this tag (vite.config.ts, kollabPluginRuntime); no other inline script is allowed.
_IMPORT_MAP = re.compile(rb'<script type="importmap">(.*?)</script>', re.S)
_HASHED_ASSET = re.compile(r"-[A-Za-z0-9_-]{8,}(?:\.[^./]+)$")
NO_STORE_HEADERS = {
    "Cache-Control": "no-store",
    "Pragma": "no-cache",
    "Expires": "0",
    "X-Content-Type-Options": "nosniff",
}


class _StaticGZipMiddleware(GZipMiddleware):
    """Compress WebUI responses without changing proxied engine headers."""

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if scope["type"] == "http" and (
            path == "/engine" or path.startswith("/engine/")
        ):
            await self.app(scope, receive, send)
            return
        if scope["type"] == "http" and scope.get("path", "").lower().endswith(
            (".gz", ".webp")
        ):
            await self.app(scope, receive, send)
            return
        await super().__call__(scope, receive, send)


class _UpdateConfig:
    """Per-app in-memory settings and successful update-check cache."""

    SETTING_DEFAULTS = {
        "kollabor.updates.check_enabled": True,
        "kollabor.updates.check_interval_hours": 24,
        "kollabor.updates.github_repo": "kollaborai/kollab",
        "kollabor.updates.timeout_seconds": 5,
        "kollabor.updates.include_prereleases": False,
    }
    SETTING_KEYS = tuple(SETTING_DEFAULTS)

    def __init__(self, settings: Mapping[str, object] | None = None):
        self.values: dict[str, object] = {}
        self.settings = {
            key: settings[key]
            for key in self.SETTING_KEYS
            if settings is not None and key in settings
        }

    def get(self, key: str, default=None):
        return self.values.get(key, self.settings.get(key, default))

    def save_key(self, key: str, value, **_kwargs) -> bool:
        self.values[key] = value
        return True


def _is_local(request: Request) -> bool:
    """Whether the page was opened on this machine (a real loopback peer)."""
    if request.client is None:
        return False
    try:
        address = ipaddress.ip_address(request.client.host.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    return address.is_loopback


def _validate_frontend_dir(directory: Path) -> Path:
    if directory.is_symlink() or not (directory / "index.html").is_file():
        raise ValueError("Frontend output must be a directory containing index.html")
    if any(asset.is_symlink() for asset in directory.rglob("*")):
        raise ValueError("Frontend assets must not be symlinks")
    return directory


def _explicit_frontend_dir() -> Path | None:
    selected = os.environ.get("KOLLAB_FRONTEND_DIST")
    if selected is None:
        return None
    if not selected:
        raise ValueError("KOLLAB_FRONTEND_DIST must name a built frontend directory containing index.html")
    return _validate_frontend_dir(Path(selected))


def _assistant_static_dir() -> Path | None:
    """Return the selected app, or the normal source/installed build."""

    selected = _explicit_frontend_dir()
    if selected is not None:
        return selected

    # An editable checkout can also contain an older packaged bundle. Its
    # freshly built source output is the implementation being developed.
    for directory in (SOURCE_ASSISTANT_STATIC_DIR, ASSISTANT_STATIC_DIR):
        if (directory / "index.html").is_file():
            return directory
    return None


def _safe_asset(root: Path, asset_path: str) -> Path | None:
    """The file ``asset_path`` names below ``root``, or None.

    None for text that leaves ``root`` (``..``, an absolute path, a symlink that points out), a NUL byte, a folder
    and a path with nothing there. The real path is held against the real root with a closing separator, so a
    sibling that only shares the root's name prefix is outside it (#980). The phone portal keeps a copy of this
    check (``plugins/hub/phone_portal.py``): the relay build ships it without this package.
    """

    if not asset_path or "\0" in asset_path:
        return None
    base = os.path.join(os.path.realpath(root), "")
    candidate = os.path.realpath(os.path.join(base, asset_path))
    if not candidate.startswith(base):
        return None
    return Path(candidate) if os.path.isfile(candidate) else None


def create_app(
    engine_url: str = "http://127.0.0.1:7433",
    transport: httpx.AsyncBaseTransport | None = None,
    *,
    bind_hosts: Sequence[str] | None = None,
    update_settings: Mapping[str, object] | None = None,
) -> FastAPI:
    # Refuse an invalid explicit selection before allocating clients or serving
    # any page; it must never become permission to use an older bundle.
    assistant_dir = _explicit_frontend_dir()
    if assistant_dir is None:
        assistant_dir = next(
            (
                directory
                for directory in (SOURCE_ASSISTANT_STATIC_DIR, ASSISTANT_STATIC_DIR)
                if (directory / "index.html").is_file()
            ),
            None,
        )
    bind_hosts = validate_bind_hosts(bind_hosts or configured_bind_hosts())
    trusted_hosts = allowed_hostnames(bind_hosts)
    interface_networks = interface_networks_for_hosts(bind_hosts)
    from importlib.metadata import version as pkg_version

    try:
        server_version = pkg_version("kollabor-webui")
    except Exception:
        server_version = ""
    try:
        kollab_version = pkg_version("kollab")
    except Exception:
        kollab_version = ""

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        app.state.engine = httpx.AsyncClient(
            base_url=engine_url,
            transport=transport,
            timeout=httpx.Timeout(10.0, read=None),
        )
        try:
            yield
        finally:
            try:
                update_service = getattr(app.state, "update_service", None)
                if update_service:
                    await update_service.shutdown()
            finally:
                await app.state.engine.aclose()

    app = FastAPI(title="Kollab WebUI", docs_url=None, redoc_url=None, lifespan=lifespan)

    channel = os.environ.get("KOLLAB_DESKTOP_CHANNEL", "stable")
    if channel not in {"stable", "nightly"}:
        channel = "unknown"

    def openapi_with_channel_identity():
        if app.openapi_schema:
            return app.openapi_schema
        schema = get_openapi(title=app.title, version=app.version, routes=app.routes)
        schema["info"]["x-kollab-channel"] = channel
        app.openapi_schema = schema
        return schema

    app.openapi = openapi_with_channel_identity
    app.state.update_check_config = _UpdateConfig(update_settings)
    app.state.update_service = None
    app.state.update_service_lock = asyncio.Lock()
    app.add_middleware(
        _StaticGZipMiddleware,
        minimum_size=500,
        exclude_content_types=("text/event-stream", "application/gzip", "image/webp"),
    )
    page_cache: dict[Path, tuple[int, int, str | None]] = {}
    page_cache_lock = asyncio.Lock()

    @app.middleware("http")
    async def private_webui_boundary(request: Request, call_next):
        path = request.url.path
        sensitive = (
            path == "/api"
            or path.startswith("/api/")
            or path == "/engine"
            or path.startswith("/engine/")
        )

        def deny(detail: str, status_code: int = 403) -> JSONResponse:
            return JSONResponse(
                {"detail": detail}, status_code=status_code, headers=NO_STORE_HEADERS
            )

        if not host_is_allowed(request.headers.get("host", ""), trusted_hosts):
            return deny(
                "Open Kollab using its configured localhost or private-interface address.",
                400,
            )
        # The supported contract is a direct private bind. Never reinterpret a
        # client-supplied forwarding chain as a private/loopback source address.
        if has_forwarded_client_headers(request.headers):
            return deny(
                "Forwarded client headers are unsupported; connect directly to Kollab.", 400
            )
        client_host = request.client.host if request.client else ""
        if sensitive and not client_in_networks(client_host, interface_networks):
            return deny("This Kollab WebUI is available only on configured private networks.")
        if sensitive and not request_origin_is_safe(request, trusted_hosts):
            return deny("API access must use the same allowed WebUI origin.")

        try:
            response = await call_next(request)
        except Exception as exc:
            if not sensitive:
                raise
            # Do not echo request URLs, headers, or exception text into bootstrap
            # diagnostics; those values may contain credentials.
            logger.warning("private WebUI request failed: %s", type(exc).__name__)
            response = JSONResponse(
                {"detail": "WebUI request failed; retry from the private Kollab address."},
                status_code=500,
                headers=NO_STORE_HEADERS,
            )
        if sensitive:
            response.headers.update(NO_STORE_HEADERS)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Content-Security-Policy", "script-src 'self'")
        response.headers.setdefault("X-Frame-Options", "DENY")
        return response


    @app.get("/api/update/check")
    async def check_update(refresh: bool = False):
        """Return the latest release and local changelog notes, if available."""
        from kollabor.updates import VersionCheckService
        from kollabor.updates.release_notes import load_recent_release_notes
        from kollabor.version import __version__

        async with app.state.update_service_lock:
            service = app.state.update_service
            if service is None:
                service = VersionCheckService(
                    app.state.update_check_config, __version__
                )
                app.state.update_service = service
        result = await service.check_status(force=refresh)
        release = result.release
        return {
            "current_version": __version__,
            "status": result.status,
            "available": result.status == "available",
            "release": ({
                "version": release.version,
                "tag_name": release.tag_name,
                "name": release.name,
                "url": release.url,
                "is_prerelease": release.is_prerelease,
            } if release else None),
            "checked_at": result.checked_at,
            "last_successful_check": result.last_successful_check,
            "retry_after_seconds": result.retry_after_seconds,
            "retry_at": result.retry_at,
            "retry_reason": result.retry_reason,
            "notes": [
                {"version": item.version, "date": item.date,
                 "sections": [{"title": s.title, "items": s.items} for s in item.sections]}
                for item in load_recent_release_notes(limit=1)
            ],
        }

    @app.post("/api/update/apply")
    async def apply_update(request: Request):
        """Run the existing safe updater without blocking the web server."""
        if not _is_local(request):
            return JSONResponse(
                {"detail": "Updates are available only on the computer running Kollab."},
                status_code=403,
                headers=NO_STORE_HEADERS,
            )
        from kollabor.updates import run_auto_update
        result = await asyncio.to_thread(run_auto_update)
        return {"success": result.success, "changed": result.changed,
                "message": result.message, "method": result.method}


    # API proxy config endpoint. Ships the engine's bearer token to the page so
    # the user does not have to paste it by hand. This server listens on
    # 127.0.0.1 plus any KOLLAB_WEBUI_HOSTS address, and sends no CORS headers,
    # so only a same-origin page on those interfaces can read it. A page opened
    # from another machine cannot reach the engine's 127.0.0.1, so it gets this
    # server's /engine proxy instead.
    @app.get("/api/config")
    async def get_config(request: Request):
        from kollabor_engine.auth import read_token_from_disk

        url = engine_url if _is_local(request) else f"{request.base_url}engine"
        token = await asyncio.to_thread(read_token_from_disk)
        if not token:
            return JSONResponse(
                {"detail": "Kollab Engine authentication is not ready; retry shortly."},
                status_code=503,
                headers=NO_STORE_HEADERS,
            )
        try:
            version_data = (
                await request.app.state.engine.get("/version", timeout=2.0)
            ).json()
            engine_version = (
                version_data.get("version", "")
                if isinstance(version_data, dict)
                else ""
            )
        except (httpx.HTTPError, ValueError, TypeError):
            engine_version = ""
        return {
            "engine_url": url,
            "token": token,
            # A page whose bundle predates (or postdates) the running engine
            # warns in the UI instead of failing on renamed API fields.
            "server_version": server_version,
            "engine_version": engine_version,
            "kollab_version": kollab_version,
        }

    # One route answers five methods, so it has one operation id; the engine's own
    # schema documents what this forwards, and /openapi.json only has to carry the title.
    @app.api_route(
        "/engine/{path:path}",
        methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"],
        include_in_schema=False,
    )
    async def engine_proxy(path: str, request: Request):
        engine = request.app.state.engine
        query = f"?{request.url.query}" if request.url.query else ""
        connection_tokens = {
            token.strip().lower()
            for value in request.headers.getlist("connection")
            for token in value.split(",")
            if token.strip()
        }
        routed_request = engine.build_request(request.method, f"/{path}{query}")
        # Judge the path the engine will route: httpx has dropped the query and
        # the fragment and resolved dot segments, so an encoded ?, # or .. cannot
        # carry a phone request past this check.
        routed = posixpath.normpath(routed_request.url.path or "/")
        base = posixpath.normpath(engine.base_url.path or "/")
        if base != "/" and (routed == base or routed.startswith(base + "/")):
            routed = routed[len(base) :] or "/"
        first = routed.lstrip("/").split("/", 1)[0]
        if first == "plugins" and not _is_local(request):
            from kollabor_engine.routes.plugins import remote_plugin_route_allowed

            if not remote_plugin_route_allowed(request.method, routed):
                return JSONResponse(
                    {"detail": "Plugin management is available only on this computer."},
                    status_code=403,
                    headers=NO_STORE_HEADERS,
                )
        if first.lower() == "phonelink" and not _is_local(request):
            return JSONResponse(
                {
                    "detail": "Phones can only be managed on the computer running Kollab."
                },
                status_code=403,
                headers=NO_STORE_HEADERS,
            )
        # Build the outbound request only after local-only guards have passed;
        # the ASGI request body remains an iterator until httpx sends it.
        upstream = engine.build_request(
            request.method,
            f"/{path}{query}",
            headers=[
                (key, value)
                for key, value in request.headers.items()
                if key.lower() not in _HOP_BY_HOP
                and key.lower() not in connection_tokens
                and key.lower() not in {"x-kollab-client-ip", "x-kollab-plugin-remote"}
                and not is_forwarded_client_header(key)
            ],
            content=request.stream(),
        )
        if first == "plugins" and not _is_local(request):
            upstream.headers["x-kollab-plugin-remote"] = "1"
        try:
            response = await engine.send(upstream, stream=True)
        except httpx.HTTPError as exc:
            logger.warning("engine proxy unavailable: %s", type(exc).__name__)
            return JSONResponse(
                {"detail": "Kollab Engine is unavailable; verify it is running."},
                status_code=502,
                headers=NO_STORE_HEADERS,
            )

        async def body():
            # Streams (SSE, the assistant transport) pass through as they come;
            # a page that leaves closes the engine side too.
            try:
                async for chunk in response.aiter_raw():
                    yield chunk
            finally:
                with anyio.CancelScope(shield=True):
                    await response.aclose()

        response_connection_tokens = {
            token.strip().lower()
            for value in response.headers.get_list("connection")
            for token in value.split(",")
            if token.strip()
        }
        response_headers = [
            (name, value)
            for name, value in response.headers.raw
            if name.decode("latin-1").lower() not in _HOP_BY_HOP
            and name.decode("latin-1").lower() not in response_connection_tokens
        ]
        proxied_response = StreamingResponse(
            body(),
            status_code=response.status_code,
        )
        proxied_response.raw_headers[:] = response_headers
        return proxied_response

    # Keep the legacy entrypoint available while the assistant-ui app rolls out.
    # Existing bookmarks and scripts may still request /app.js directly.
    @app.get("/app.js")
    async def script():
        return FileResponse(
            LEGACY_STATIC_DIR / "app.js", media_type="application/javascript"
        )

    async def page(directory: Path) -> Response:
        # Always revalidated: a cached entry page keeps loading the previous
        # build's hashed assets after a rebuild. The assets themselves can cache.
        index = directory / "index.html"
        if (
            directory.is_symlink()
            or index.is_symlink()
            or _safe_asset(directory, "index.html") is None
        ):
            return JSONResponse({"detail": "Not found"}, status_code=404)
        headers = {"Cache-Control": "no-cache"}
        # The import map that gives web plugins the app's React is the page's one inline
        # script; the policy allows exactly that text by its hash (#1028).
        async with page_cache_lock:
            try:
                stat = await anyio.to_thread.run_sync(index.stat)
                cached = page_cache.get(index)
                if cached is None or cached[:2] != (stat.st_mtime_ns, stat.st_size):
                    def import_map_hash() -> str | None:
                        found = _IMPORT_MAP.search(index.read_bytes())
                        if not found:
                            return None
                        return base64.b64encode(
                            hashlib.sha256(found.group(1)).digest()
                        ).decode()

                    digest = await anyio.to_thread.run_sync(import_map_hash)
                    page_cache[index] = (stat.st_mtime_ns, stat.st_size, digest)
                else:
                    digest = cached[2]
            except OSError:
                digest = None
        if digest:
            headers["Content-Security-Policy"] = f"script-src 'self' 'sha256-{digest}'"
        return FileResponse(index, media_type="text/html", headers=headers)

    @app.get("/")
    async def index():
        return await page(assistant_dir or LEGACY_STATIC_DIR)

    @app.get("/plugins/{plugin_id}/web/{asset_path:path}")
    async def plugin_asset(plugin_id: str, asset_path: str, request: Request):
        from kollabor_plugins.packages import _ID, _read_registry, files_sha256_with_asset_snapshot

        missing = JSONResponse({"detail": "Not found"}, status_code=404)
        is_dev = plugin_id.endswith("@dev")
        base_id = plugin_id[:-4] if is_dev else plugin_id
        if not _ID.fullmatch(base_id):
            return missing
        parts = asset_path.split("/")
        if any(not part or part.startswith(".") for part in parts):
            return missing
        extensions = {".js", ".mjs", ".css", ".png", ".woff2", ".json"}
        if Path(asset_path).suffix not in extensions:
            return missing
        home = Path.home() / ".kollab"
        try:
            def resolve_asset():
                registry = _read_registry(home / "plugins.json")
                if is_dev:
                    folder = registry["dev"].get(base_id)
                    if not isinstance(folder, str):
                        return None
                    root = Path(folder).resolve()
                    approved = None
                else:
                    record = registry["plugins"].get(base_id)
                    if not isinstance(record, dict) or not record.get("enabled") or base_id in registry["dev"]:
                        return None
                    installed_root = (home / "plugins").resolve()
                    plugin_root = installed_root / base_id
                    if plugin_root.is_symlink():
                        return None
                    root = plugin_root.resolve()
                    if root.parent != installed_root:
                        return None
                    approved = record.get("files_sha256")
                    if not isinstance(approved, str) or not approved:
                        return None
                web = root / "web"
                dist = web / "dist"
                if web.is_symlink() or dist.is_symlink() or not dist.resolve().is_relative_to(root):
                    return None
                asset = _safe_asset(dist, asset_path)
                if asset is None:
                    return None
                relative = asset.relative_to(dist.resolve())
                if any(part.startswith(".") for part in relative.parts) or asset.suffix not in extensions:
                    return None
                return root, asset, approved

            resolved = await anyio.to_thread.run_sync(resolve_asset)
            if resolved is None:
                return missing
            root, asset, approved_hash = resolved
            if not is_dev:
                # Hash and snapshot the package in one worker-thread traversal.
                last_modified = await anyio.to_thread.run_sync(lambda: asset.stat().st_mtime)
                digest, contents = await anyio.to_thread.run_sync(
                    files_sha256_with_asset_snapshot, root, asset
                )
                if digest != approved_hash:
                    contents.close()
                    return missing
                etag = f'"{approved_hash}"'
                if any(
                    candidate.strip() in {"*", etag, f"W/{etag}"}
                    for candidate in request.headers.get("if-none-match", "").split(",")
                ):
                    contents.close()
                    return Response(
                        status_code=304,
                        content=b"",
                        headers={"ETag": etag, "Last-Modified": formatdate(last_modified, usegmt=True)},
                    )
                media_type = mimetypes.guess_type(asset.name)[0] or "application/octet-stream"

                def body():
                    try:
                        while chunk := contents.read(64 * 1024):
                            yield chunk
                    finally:
                        contents.close()

                try:
                    return StreamingResponse(
                        body(),
                        media_type=media_type,
                        background=BackgroundTask(contents.close),
                        headers={"ETag": etag, "Last-Modified": formatdate(last_modified, usegmt=True)},
                    )
                except Exception:
                    contents.close()
                    raise
        except (OSError, ValueError, RuntimeError):
            return missing
        return FileResponse(asset) if asset is not None else missing

    @app.get("/{asset_path:path}")
    async def static_or_spa(asset_path: str):
        """Serve hashed Vite assets and fall back to the SPA entrypoint.

        Vite emits relative asset URLs, so this route intentionally handles
        arbitrary nested paths (for example ``assets/index-<hash>.js``).  A
        missing path is an SPA navigation when assistant-ui is installed; the
        legacy index remains the fallback for Python-only/old installations.
        """

        if assistant_dir is not None:
            asset = _safe_asset(assistant_dir, asset_path)
            if asset is not None:
                headers = {}
                if asset_path.startswith("assets/") and _HASHED_ASSET.search(asset.name):
                    headers["Cache-Control"] = "public, max-age=31536000, immutable"
                return FileResponse(asset, headers=headers)
            return await page(assistant_dir)

        asset = _safe_asset(LEGACY_STATIC_DIR, asset_path)
        if asset is not None:
            return FileResponse(asset)
        return await page(LEGACY_STATIC_DIR)

    return app
