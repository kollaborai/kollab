"""FastAPI server for serving the Kollab UI."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import ipaddress
import logging
import mimetypes
import os
import posixpath
import re
from collections.abc import Sequence
from contextlib import asynccontextmanager
from email.utils import formatdate
from pathlib import Path

import anyio
import httpx
from fastapi import FastAPI, Request, WebSocket  # type: ignore[import-not-found]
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
            # The engine is on this computer, where a proxy does not lead (#3575). With a transport of its own httpx
            # looks for no proxy, and still trusts the certificates of SSL_CERT_FILE.
            transport=transport or httpx.AsyncHTTPTransport(),
            timeout=httpx.Timeout(10.0, read=None),
        )
        try:
            yield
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
    app.add_middleware(
        _StaticGZipMiddleware,
        minimum_size=500,
        exclude_content_types=("text/event-stream", "application/gzip", "image/webp"),
    )
    page_cache: dict[Path, tuple[int, int, str | None]] = {}
    page_cache_lock = asyncio.Lock()

    def boundary_denial(request, *, sensitive: bool, websocket: bool = False):
        """Return the shared private WebUI boundary denial, if any."""
        if not host_is_allowed(request.headers.get("host", ""), trusted_hosts):
            return (
                "Open Kollab using its configured localhost or private-interface address.",
                400,
            )
        if has_forwarded_client_headers(request.headers):
            return (
                "Forwarded client headers are unsupported; connect directly to Kollab.",
                400,
            )
        client_host = request.client.host if request.client else ""
        if sensitive and not client_in_networks(client_host, interface_networks):
            return "This Kollab WebUI is available only on configured private networks.", 403
        origin = request.headers.get("origin")
        if websocket and not _is_local(request) and not origin:
            return "WebSocket access requires the allowed WebUI origin.", 403
        if sensitive and not request_origin_is_safe(request, trusted_hosts):
            return "API access must use the same allowed WebUI origin.", 403
        return None

    def engine_route_denial(request, routed: str, method: str = "GET"):
        """Shared local-only and plugin route guards for HTTP and WebSocket proxying."""
        first = routed.lstrip("/").split("/", 1)[0]
        if first == "plugins" and not _is_local(request):
            from kollabor_engine.routes.plugins import remote_plugin_route_allowed

            if not remote_plugin_route_allowed(method, routed):
                return "Plugin management is available only on this computer."
        if first.lower() == "phonelink" and not _is_local(request):
            return "Phones can only be managed on the computer running Kollab."
        return None

    def valid_websocket_close_code(code: int) -> int:
        if (
            code < 1000
            or code >= 5000
            or code in {1004, 1005, 1006, 1015}
            or 1016 <= code < 3000
        ):
            return 1011
        return code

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

        denial = boundary_denial(request, sensitive=sensitive)
        if denial:
            return deny(*denial)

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
        response.headers.setdefault("Content-Security-Policy", "script-src 'self'; worker-src 'self' blob:")
        response.headers.setdefault("X-Frame-Options", "DENY")
        return response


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

    @app.websocket("/engine/{path:path}")
    async def engine_websocket_proxy(websocket: WebSocket, path: str):
        denial = boundary_denial(websocket, sensitive=True, websocket=True)
        if denial:
            await websocket.close(code=1008, reason=denial[0][:120])
            return

        engine = websocket.app.state.engine
        query = f"?{websocket.url.query}" if websocket.url.query else ""
        routed_request = engine.build_request("GET", f"/{path}{query}")
        routed = posixpath.normpath(routed_request.url.path or "/")
        base = posixpath.normpath(engine.base_url.path or "/")
        if base != "/" and (routed == base or routed.startswith(base + "/")):
            routed = routed[len(base) :] or "/"
        route_denial = engine_route_denial(websocket, routed)
        if route_denial:
            await websocket.close(code=1008, reason=route_denial[:120])
            return

        connection_tokens = {
            token.strip().lower()
            for value in websocket.headers.getlist("connection")
            for token in value.split(",")
            if token.strip()
        }
        forwarded_headers = [
            (name.decode("latin-1"), value.decode("latin-1"))
            for name, value in websocket.headers.raw
            if name.decode("latin-1").lower() not in _HOP_BY_HOP
            and name.decode("latin-1").lower() not in connection_tokens
            and not is_forwarded_client_header(name.decode("latin-1"))
            and not name.decode("latin-1").lower().startswith("x-kollab-")
            and not name.decode("latin-1").lower().startswith("sec-websocket-")
        ]
        if (
            routed.lstrip("/").split("/", 1)[0] == "plugins"
            and not _is_local(websocket)
        ):
            forwarded_headers.append(("x-kollab-plugin-remote", "1"))
        client_protocols = websocket.headers.get("sec-websocket-protocol", "")
        offered_protocols = [
            item.strip() for item in client_protocols.split(",") if item.strip()
        ]
        upstream_url = str(routed_request.url).replace("http://", "ws://", 1).replace(
            "https://", "wss://", 1
        )

        try:
            from websockets.asyncio.client import connect

            upstream = await connect(
                upstream_url,
                additional_headers=forwarded_headers,
                subprotocols=offered_protocols or None,
                max_size=16 * 1024 * 1024,  # the engine's own frame limit
                max_queue=8,
                close_timeout=2,  # a device that left mid-stream must not hold the engine side open
                compression=None,
                proxy=None,  # the engine is on this computer; never send this through an outside proxy
            )
        except Exception as exc:
            logger.warning("engine WebSocket proxy unavailable: %s", type(exc).__name__)
            await websocket.close(code=1011, reason="Kollab Engine is unavailable.")
            return

        await websocket.accept(subprotocol=upstream.subprotocol)

        async def client_to_engine():
            while True:
                message = await websocket.receive()
                if message["type"] == "websocket.disconnect":
                    code = message.get("code") or 1000
                    # 1005: a browser closed without giving a code.
                    return (1000 if code == 1005 else code), message.get("reason") or ""
                if message.get("text") is not None:
                    await upstream.send(message["text"])
                elif message.get("bytes") is not None:
                    await upstream.send(message["bytes"])

        async def engine_to_client():
            from websockets.exceptions import ConnectionClosed

            try:
                async for message in upstream:
                    if isinstance(message, str):
                        await websocket.send_text(message)
                    else:
                        await websocket.send_bytes(message)
            except ConnectionClosed:
                pass
            return upstream.close_code or 1000, upstream.close_reason or ""

        client_task = asyncio.create_task(client_to_engine())
        engine_task = asyncio.create_task(engine_to_client())
        try:
            done, pending = await asyncio.wait(
                {client_task, engine_task}, return_when=asyncio.FIRST_COMPLETED
            )
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            finished = client_task if client_task in done else engine_task
            try:
                code, reason = finished.result()
            except Exception:
                code, reason = 1011, "WebSocket relay ended unexpectedly."
            code = valid_websocket_close_code(code)
            await upstream.close(code=code, reason=reason)
            if finished is engine_task:
                # The browser may have left while a frame was on its way to it.
                with contextlib.suppress(Exception):
                    await websocket.close(code=code, reason=reason)
        finally:
            for task in (client_task, engine_task):
                if not task.done():
                    task.cancel()
            await asyncio.gather(client_task, engine_task, return_exceptions=True)
            if not upstream.close_code:
                await upstream.close()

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
        route_denial = engine_route_denial(request, routed, request.method)
        if route_denial:
            return JSONResponse(
                {"detail": route_denial},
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
        first = routed.lstrip("/").split("/", 1)[0]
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

    def frontend_unavailable() -> JSONResponse:
        return JSONResponse(
            {"detail": "Web UI frontend is missing. Update or reinstall Kollab."},
            status_code=503,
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
            headers["Content-Security-Policy"] = f"script-src 'self' 'sha256-{digest}'; worker-src 'self' blob:"
        return FileResponse(index, media_type="text/html", headers=headers)

    @app.get("/")
    async def index():
        if assistant_dir is None:
            return frontend_unavailable()
        return await page(assistant_dir)

    @app.get("/plugins/{plugin_id}/web/{asset_path:path}")
    async def plugin_asset(plugin_id: str, asset_path: str, request: Request):
        from kollabor_plugins.packages import _ID, _read_registry, files_sha256, files_sha256_with_asset_snapshot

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
                    if base_id in registry["dev"]:
                        return None
                    from kollabor_plugins.registry import (
                        _bundled_plugins_dir,
                        bundled_plugin_package_root,
                        plugin_entries,
                    )

                    package_root = bundled_plugin_package_root(base_id)
                    builtin = (
                        next(
                            (
                                entry
                                for entry in plugin_entries()
                                if entry.get("id") == base_id
                                and entry.get("kind") == "built-in"
                                and entry.get("source") == "bundled"
                            ),
                            None,
                        )
                        if package_root is not None
                        else None
                    )
                    if package_root is not None and builtin is not None:
                        if builtin.get("enabled") is not True or builtin.get("state") != "ok":
                            return None
                        bundle_dir = _bundled_plugins_dir()
                        if bundle_dir is None or bundle_dir.is_symlink() or package_root.is_symlink():
                            return None
                        root = package_root.resolve()
                        if root.parent != bundle_dir.resolve():
                            return None
                        if builtin.get("uses"):
                            from kollabor_plugins.bundled_approval import approved_bundle
                            approved_root, approval = approved_bundle(home, registry, base_id)
                            if approved_root.resolve() != root:
                                return None
                            approved = approval["files_sha256"]
                        else:
                            approved = files_sha256(root)
                    else:
                        record = registry["plugins"].get(base_id)
                        if not isinstance(record, dict) or not record.get("enabled"):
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
        arbitrary nested paths (for example ``assets/index-<hash>.js``). A
        missing path is an SPA navigation when assistant-ui is installed.
        """

        if assistant_dir is None:
            return frontend_unavailable()
        asset = _safe_asset(assistant_dir, asset_path)
        if asset is not None:
            headers = {}
            if asset_path.startswith("assets/") and _HASHED_ASSET.search(asset.name):
                headers["Cache-Control"] = "public, max-age=31536000, immutable"
            return FileResponse(asset, headers=headers)
        return await page(assistant_dir)

    return app
