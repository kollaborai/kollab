"""FastAPI application and session registry."""

import asyncio
import json
import logging
import os
import re
import time
import traceback
from contextlib import asynccontextmanager
from typing import Any, Dict, Optional

from fastapi import Depends, FastAPI, HTTPException, Request  # type: ignore[import-not-found]
from fastapi.middleware.cors import CORSMiddleware  # type: ignore[import-not-found]
from fastapi.responses import JSONResponse  # type: ignore[import-not-found]
from starlette.requests import HTTPConnection

from .auth import validate_token
from .daemon_pool import get_daemon_pool
from .hub_bridge import HubBridge
from .runtime_version import get_engine_runtime_version
from .session import EngineSession

logger = logging.getLogger(__name__)

# Global session registry
_sessions: Dict[str, EngineSession] = {}
_start_time = time.time()


def _profile_has_configured_api_credentials(profile: object) -> bool:
    """Check credential presence without resolving or migrating secrets."""
    if getattr(profile, "api_key_invalidated", False):
        return False

    get_env_value = getattr(profile, "_get_env_value", None)
    if callable(get_env_value) and get_env_value("API_KEY"):
        return True

    get_global_env_value = getattr(profile, "_get_global_env_value", None)
    if callable(get_global_env_value) and get_global_env_value("API_KEY"):
        return True

    raw_api_key = str(getattr(profile, "api_key", "") or "").strip()
    return bool(raw_api_key and not raw_api_key.startswith("<"))


def get_session_registry() -> Dict[str, EngineSession]:
    return _sessions


def _webui_halted_detail(detail: str) -> str:
    """Remove terminal repair commands from halt errors returned to the page."""
    lowered = detail.casefold()
    if "halt.json is unreadable" in lowered:
        return (
            "This workspace is held because its network halt record is unreadable. "
            "The page will keep it closed until the record is repaired."
        )
    if "kollab --" in lowered or "in a terminal" in lowered:
        return (
            "This workspace is held by a network halt. Open Settings → Network "
            "to review the available resume controls."
        )
    return detail


# Opens in flight, so concurrent requests for one agent share a single attach.
_adopting: Dict[str, "asyncio.Future[Any]"] = {}


async def _adopt(
    found: Dict[str, Any],
    *,
    owned: bool = False,
    webui_owned: bool = False,
    handover_store: Any = None,
) -> EngineSession:
    if owned or webui_owned:
        session = await EngineSession.adopt(
            found, owned=owned, webui_owned=webui_owned
        )
    else:
        session = await EngineSession.adopt(found)
    if webui_owned and handover_store is not None:
        session.on_persistence_changed = handover_store.register_session

    # Registered before the open settles: a request that arrives after it
    # finds the session instead of opening the agent a second time.
    existing = _sessions.setdefault(session.session_id, session)
    if existing is not session:
        await session.shutdown(stop_daemon=False)
    return existing


def _finish_opening(session_id: str, opening: "asyncio.Future[Any]") -> None:
    """Forget a finished open and retrieve failures even when its waiter left."""
    if _adopting.get(session_id) is opening:
        _adopting.pop(session_id, None)
    if not opening.cancelled():
        opening.exception()


async def _open_remote(handle: str) -> Optional[EngineSession]:
    """An agent@device on another computer of this folder's network (remote_attach)."""
    from .remote_attach import open_remote_agent

    started = time.perf_counter()
    try:
        found = await open_remote_agent(handle, _sessions)
    finally:
        duration = time.perf_counter() - started
        logger.info(
            "Remote agent open for %s completed in %.3f seconds",
            handle,
            duration,
            extra={"duration_seconds": duration},
        )
    return await _adopt(found) if found else None


async def _discover_and_adopt_named_session(
    request: HTTPConnection, session_id: str
) -> Optional[EngineSession]:
    discovered = await asyncio.to_thread(
        HubBridge().discover_sessions, use_cache=False
    )
    found = next(
        (
            row
            for row in discovered
            # This engine's own daemon, still starting, is not another agent.
            if row["session_id"] == session_id and not get_daemon_pool().owns(row)
        ),
        None,
    )
    if found is not None and found.get("halted"):
        # A halt waiter runs no turn: nothing to attach, the web shows its line.
        raise HTTPException(
            status_code=409, detail=_webui_halted_detail(found["halted"])
        )
    if found is not None:
        try:
            store = getattr(request.app.state, "handover_store", None)
        except (AttributeError, KeyError):
            store = None
        persistent = None
        if store is not None:
            persistent = next(
                (
                    row
                    for row in store.reown_rows([found])
                    if row.get("session_id") == session_id
                ),
                None,
            )
        try:
            if persistent is not None:
                return await _adopt(
                    persistent,
                    owned=True,
                    webui_owned=True,
                    handover_store=store,
                )
            return await _adopt(found)
        except Exception as e:
            logger.warning("could not open session %s: %s", session_id, e)
            raise HTTPException(
                status_code=503, detail=f"could not open this agent: {e}"
            )
    if "@" in session_id:
        try:
            return await _open_remote(session_id)
        except Exception as e:
            logger.warning("could not open session %s: %s", session_id, e)
            raise HTTPException(
                status_code=503, detail=f"could not open this agent: {e}"
            )
    return None


async def open_named_session(
    request: HTTPConnection, *, session_id: Optional[str] = None
) -> Optional[EngineSession]:
    """Attach a discovered live agent named by a route or proxy request.

    Every live agent on this computer is listed (HubBridge.discover_sessions),
    but only sessions in the registry answer the session routes. A terminal
    agent or another engine's daemon gets its registry entry here, on the
    first request that names it, and so does an agent@device on another
    computer of this folder's network; an unknown id falls through to the
    route's own 404.
    """
    session_id = session_id or request.path_params.get("session_id")
    if not session_id:
        return None
    existing = _sessions.get(session_id)
    if existing is not None:
        refresh_workspace = getattr(existing, "_schedule_remote_workspace_refresh", None)
        if callable(refresh_workspace):
            refresh_workspace()
        return existing
    opening = _adopting.get(session_id)
    if opening is None:
        opening = asyncio.ensure_future(
            _discover_and_adopt_named_session(request, session_id)
        )
        _adopting[session_id] = opening
        opening.add_done_callback(lambda task: _finish_opening(session_id, task))
    return await asyncio.shield(opening)


async def _warm_model_choices() -> None:
    """Fill the model picker's cache in the background so no page waits for it (#953)."""
    try:
        from .routes.profiles import warm_model_choices

        await warm_model_choices()
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001 -- the picker still works; it warms on the first ask
        logger.warning("model picker warm-up failed", exc_info=True)


def stop_daemon_on_shutdown(
    session: Any, *, mode: str, desktop: bool, restarting: bool = False
) -> bool:
    """Whether engine shutdown stops this session's agent (#2674).

    "keep" leaves every agent running. Inside the desktop app the app itself
    stops agents (Stop Agents) through the engine before it quits, so shutdown
    leaves them. "stop" stops every agent, unless this shutdown is an orderly
    restart (``/handover`` was called), which hands web UI agents to the next
    engine. Otherwise only agents the web UI does not own are stopped.
    """
    if mode == "keep" or desktop:
        return False
    if mode == "stop" and not restarting:
        return True
    return not session.webui_owned


@asynccontextmanager
async def _engine_lifespan(app: FastAPI):
    """Reown WebUI agents at startup; detach only those agents at shutdown."""
    from kollabor_ai.jobs import migrate_legacy_keys
    from kollabor_config.config_utils import get_global_config_path
    from kollabor_config.service import ConfigService

    config_path = get_global_config_path()
    config = ConfigService(config_path, fast_mode=True, initialize=False)
    config.reload()
    migrate_legacy_keys(config, config_path)

    store = getattr(app.state, "handover_store", None)
    from .routes.sessions import set_handover_store

    set_handover_store(store)
    warm_task: Optional["asyncio.Task[None]"] = None
    supervisor_task: Optional["asyncio.Task[None]"] = None
    try:
        if store is not None:
            pending = store.acquire()
            store.prune_dead_sessions()
            if pending:
                from .hub_bridge import HubBridge

                try:
                    discovered = await asyncio.to_thread(
                        HubBridge().discover_sessions, use_cache=False
                    )
                except Exception:
                    # The manifest is independently sufficient to verify each
                    # local PID/socket tuple if presence is temporarily offline.
                    logger.warning("HubBridge discovery unavailable during reown", exc_info=True)
                    discovered = []
                for row in store.reown_rows(discovered):
                    session_id = str(row["session_id"])
                    if session_id in _sessions:
                        continue
                    try:
                        from .session import EngineSession

                        session = await EngineSession.adopt(
                            row, owned=True, webui_owned=True
                        )

                        session.on_persistence_changed = store.register_session
                        _sessions[session_id] = session
                        logger.info(
                            "reowned WebUI session %s (pid %s)",
                            session_id,
                            row.get("daemon_pid"),
                        )
                    except Exception:
                        # Keep the durable record. A busy/unavailable daemon can
                        # be retried on the next engine start; never stop it here.
                        logger.exception("could not reown WebUI session %s", session_id)
        pending_mcp = getattr(app.state, "mcp_remote_authorization_pending", None)
        if pending_mcp is not None:
            journal = None
            claimed = False
            try:
                if store is None:
                    raise ValueError("Remote MCP recovery requires an engine owner")
                from .mcp_recovery_journal import MCPRecoveryJournal

                # An agent can be attached from engines on different ports;
                # a shared claim prevents either from skipping the other's records.
                journal = MCPRecoveryJournal(store.path.parent / "mcp-authorization")
                journal.__enter__()
                claimed = True
                pending_mcp.attach_journal(journal)
                pending_mcp.start_recovery()
                app.state.mcp_recovery_journal = journal
                app.state.mcp_remote_authorization = pending_mcp
            except BaseException as exc:
                if claimed and journal is not None:
                    journal.__exit__(None, None, None)
                if not isinstance(exc, Exception):
                    raise
                await pending_mcp.close()
                logger.warning("Remote MCP authorization recovery is unavailable")
            finally:
                app.state.mcp_remote_authorization_pending = None
        logger.info("Engine started")
        import sys

        if "--no-plugins" not in sys.argv[1:]:
            from kollabor_plugins.services import supervise_services

            dispatcher = getattr(app.state, "plugin_dispatcher", None)
            if dispatcher is not None:
                await dispatcher.warm()
            engine_url = getattr(app.state, "plugin_engine_url", None)
            supervisor = supervise_services(engine_url=engine_url) if engine_url else supervise_services()
            supervisor_task = asyncio.create_task(supervisor, name="plugin-supervisor")
        if getattr(app.state, "warm_model_choices", False):  # set by `serve`, never by a test's app
            warm_task = asyncio.create_task(_warm_model_choices(), name="model-picker-warm")
        phone_link = getattr(app.state, "phone_link", None)
        if phone_link is not None:
            try:
                await phone_link.start()
            except ValueError:
                logger.warning("PhoneLink is unavailable in this engine; local chat remains available")
        yield
    finally:
        try:
            from .routes.code import shutdown_terminal_links

            await shutdown_terminal_links(app)
        except Exception:
            logger.exception("terminal link cleanup failed")
        if supervisor_task is not None:
            supervisor_task.cancel()
            await asyncio.gather(supervisor_task, return_exceptions=True)
        try:
            if warm_task is not None:
                warm_task.cancel()
                await asyncio.gather(warm_task, return_exceptions=True)
            from kollabor.llm import acp_discovery

            await acp_discovery.stop_warming()
        except Exception:
            logger.exception("Model picker warm-up shutdown failed")
        jobs = getattr(app.state, "plugin_jobs", None)
        if jobs is not None:
            try:
                await jobs.close()
            except Exception:
                logger.exception("Plugin job shutdown failed")
        controls = getattr(app.state, "plugin_service_controls", None)
        if controls is not None:
            try:
                await controls.shutdown()
            except Exception:
                logger.exception("Plugin service controls shutdown failed")
        dispatcher = getattr(app.state, "plugin_dispatcher", None)
        if dispatcher is not None:
            try:
                await dispatcher.shutdown()
            except Exception:
                logger.exception("Plugin dispatcher shutdown failed")
        from .routes.update import shutdown_update_service

        try:
            await shutdown_update_service(app)
        except Exception:
            logger.exception("Update check shutdown failed")
        phone_link = getattr(app.state, "phone_link", None)
        if phone_link is not None:
            try:
                await phone_link.close()
            except Exception:
                logger.exception("PhoneLink close failed")
        remote_mcp = (getattr(app.state, "mcp_remote_authorization", None)
                      or getattr(app.state, "mcp_remote_authorization_pending", None))
        journal_safe_to_close = remote_mcp is None
        if remote_mcp is not None:
            try:
                await remote_mcp.close()
                journal_safe_to_close = True
            except Exception:
                logger.warning("Remote MCP authorization cleanup failed")
        recovery_journal = getattr(app.state, "mcp_recovery_journal", None)
        if recovery_journal is not None and journal_safe_to_close:
            try:
                recovery_journal.__exit__(None, None, None)
            except Exception:
                logger.warning("Remote MCP recovery storage close failed")
        callback_mailbox = getattr(app.state, "mcp_callback_mailbox", None)
        if callback_mailbox is not None:
            try:
                await callback_mailbox.aclose()
            except Exception:
                logger.warning("Remote MCP callback service close failed")
        voice = getattr(app.state, "voice", None)
        if voice is not None:
            try:
                await voice.shutdown()
            except Exception:
                logger.exception("Voice shutdown failed")
        try:
            config.reload()  # the setting may have changed since start
            quit_mode = str(config.get("application.quit_agents", "ask") or "ask")
            in_desktop = bool(os.environ.get("KOLLAB_DESKTOP_CHANNEL"))
            restarting = bool(getattr(app.state, "handover_prepared", False))
            for session in list(_sessions.values()):
                try:
                    await session.shutdown(
                        stop_daemon=stop_daemon_on_shutdown(
                            session, mode=quit_mode, desktop=in_desktop, restarting=restarting
                        )
                    )
                except Exception:
                    logger.exception("session shutdown failed for %s", session.session_id)
            _sessions.clear()
            logger.info("Engine shutdown - persistent WebUI agents detached")
        finally:
            if store is not None:
                store.close()
            set_handover_store(None)


def _wire_voice(app: FastAPI, port: Optional[int]) -> None:
    """Build the voice runtime (nothing starts until a voice session is created)."""
    from kollabor_voice.control import service_root

    from .auth import get_token, read_token_from_disk
    from .voice_control import VoiceControl
    from .voice_livekit import LiveKitRuntime

    runtime = LiveKitRuntime(
        engine_url=lambda: f"http://127.0.0.1:{port or 7433}",
        engine_token=lambda: get_token() or read_token_from_disk(),
        log_dir=service_root() / "logs",
    )
    from .voice_settings import VoiceSettingsService

    app.state.voice = VoiceControl(
        runtime=runtime, registry=get_session_registry, settings=VoiceSettingsService()
    )


def create_app(port: Optional[int] = None) -> FastAPI:
    app = FastAPI(
        title="Kollab Engine",
        description="AI engine API - conversations, tools, permissions",
        version="0.1.0",
        lifespan=_engine_lifespan,
    )
    app.state.mcp_remote_authorization = None
    app.state.mcp_remote_authorization_pending = None
    app.state.mcp_recovery_journal = None
    app.state.mcp_callback_mailbox = None
    callback_uri = os.environ.get("KOLLAB_MCP_REMOTE_CALLBACK_URI", "")
    if callback_uri and os.environ.get("KOLLAB_MCP_REMOTE_AUTH_EXPERIMENTAL") == "1":
        from .mcp_remote_authorization import RemoteMCPAuthorizationBroker

        try:
            mailbox = None
            reference = os.environ.get("KOLLAB_MCP_REMOTE_MAILBOX_SECRET_REF", "")
            if reference:
                if not re.fullmatch(r"mcp-callback-service-[0-9a-f]{32}", reference):
                    raise ValueError
                from kollabor_agent.mcp_oauth import validate_remote_callback_uri
                from kollabor_ai import profile_manager

                from .mcp_callback_mailbox import _unique_pairs
                from .mcp_callback_mailbox_client import CallbackMailboxClient

                raw = profile_manager._keyring_get(reference)
                if not isinstance(raw, str) or len(raw) > 4096:
                    raise ValueError
                record = json.loads(raw, object_pairs_hook=_unique_pairs)
                if (not isinstance(record, dict) or set(record) != {"callback_uri", "secret"}
                        or record["callback_uri"] != validate_remote_callback_uri(callback_uri)
                        or not isinstance(record["secret"], str)):
                    raise ValueError
                mailbox = CallbackMailboxClient(callback_uri, record["secret"])
            app.state.mcp_remote_authorization_pending = RemoteMCPAuthorizationBroker(
                callback_uri, lambda session_id: get_session_registry().get(session_id), mailbox=mailbox
            )
            app.state.mcp_callback_mailbox = mailbox
        except Exception:
            logger.warning("Remote MCP callback configuration is invalid")
    from .routes.plugins import PluginDispatcher, PluginEventHub, PluginServiceControls, PluginTokenStore

    app.state.plugin_events = PluginEventHub()
    app.state.plugin_tokens = PluginTokenStore()
    app.state.plugin_engine_url = f"http://127.0.0.1:{port}" if port is not None else None
    app.state.plugin_service_controls = PluginServiceControls(
        app.state.plugin_events, engine_url=app.state.plugin_engine_url
    )
    app.state.plugin_dispatcher = PluginDispatcher(app.state.plugin_events, app.state.plugin_tokens)
    from .plugin_jobs import PluginJobs

    app.state.plugin_jobs = PluginJobs(
        app.state.plugin_events, app.state.plugin_dispatcher,
        app.state.plugin_service_controls, app.state.plugin_engine_url,
    )
    _wire_voice(app, port)
    from .phone_link import PhoneLink

    app.state.phone_link = PhoneLink(
        app,
        port=port,
        open_phone_bridge=getattr(getattr(app.state, "voice", None), "open_phone_bridge", None),
    )
    if port is not None:
        from .handover import HandoverStore

        app.state.handover_store = HandoverStore(port)
    else:
        # Apps embedded in tests/other integrations without a listening port
        # retain the original non-persistent session lifecycle.
        app.state.handover_store = None

    # Auth middleware
    @app.middleware("http")
    async def auth_middleware(request: Request, call_next):
        import os
        import sys

        path = request.scope["path"]
        if "--no-plugins" in sys.argv[1:] and (path == "/plugins" or path.startswith("/plugins/")):
            return JSONResponse(status_code=404, content={"detail": "Plugins are disabled"})

        from .routes.plugins import remote_plugin_route_allowed

        if any(value.strip() == "1" for value in request.headers.getlist("x-kollab-plugin-remote")):
            if not remote_plugin_route_allowed(request.method, request.scope["path"]):
                return JSONResponse(status_code=403, content={"detail": "Plugin management is local only"})

        # Skip auth for tests if env var is set
        if os.environ.get("KOLLAB_ENGINE_BYPASS_AUTH") == "1" and "pytest" in sys.modules:
            return await call_next(request)

        # Skip auth for CORS preflight requests
        if request.method == "OPTIONS":
            return await call_next(request)

        # Skip auth for health/version/status/ready endpoints
        if request.url.path in ("/health", "/version", "/status", "/ready", "/"):
            return await call_next(request)

        auth_header = request.headers.get("Authorization", "")
        if not auth_header.startswith("Bearer "):
            return JSONResponse(
                status_code=401, content={"detail": "Missing bearer token"}
            )

        token = auth_header[7:]
        if not validate_token(token) and not app.state.plugin_tokens.authorize(
            token, request.method, request.scope["path"], app.state.plugin_events,
            request.scope.get("query_string", b""),
        ):
            return JSONResponse(status_code=401, content={"detail": "Invalid token"})

        return await call_next(request)

    def error_response(request: Request, exc: Exception) -> JSONResponse:
        tb = "".join(traceback.format_exception(exc))
        logger.error(
            f"Unhandled exception on {request.method} {request.url.path}:\n{tb}"
        )
        return JSONResponse(
            status_code=500,
            content={"detail": str(exc), "type": type(exc).__name__},
        )

    # Between auth and CORS: a crash becomes a JSON 500 that still carries CORS
    # headers. The exception handler below runs outside CORS, so on its own the
    # browser reported "Failed to fetch" instead of the error.
    @app.middleware("http")
    async def error_middleware(request: Request, call_next):
        try:
            return await call_next(request)
        except Exception as exc:
            return error_response(request, exc)

    # Registered last so it wraps auth_middleware: a short-circuited 401 still
    # gets CORS headers, otherwise the browser reports an opaque CORS failure
    # instead of the real "unauthorized".
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],  # local only - bound to 127.0.0.1
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Global exception handler - ensures all 500s return JSON (not plain text)
    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        return error_response(request, exc)

    # Mount routes
    from .routes.artifacts import router as artifacts_router
    from .routes.loadouts import router as loadouts_router
    from .routes.mcp import router as mcp_router
    from .routes.media import router as media_router
    from .routes.messages import router as messages_router
    from .routes.panels import network_router as halt_panels_router
    from .routes.panels import router as panels_router
    from .routes.panels import setup_router
    from .routes.permissions import router as permissions_router
    from .routes.profiles import router as profiles_router
    from .routes.sessions import router as sessions_router
    from .routes.stream import router as stream_router
    from .routes.web_queue import router as web_queue_router

    opens = [Depends(open_named_session)]
    app.include_router(sessions_router, dependencies=opens)
    app.include_router(stream_router, dependencies=opens)
    app.include_router(web_queue_router, dependencies=opens)
    app.include_router(messages_router, dependencies=opens)
    app.include_router(permissions_router, dependencies=opens)
    app.include_router(profiles_router)
    app.include_router(loadouts_router)
    app.include_router(mcp_router)
    app.include_router(panels_router, dependencies=opens)
    app.include_router(halt_panels_router)
    app.include_router(setup_router)

    from .routes.agent_types import router as agent_types_router
    from .routes.agents import router as agents_router
    from .routes.agents import skills_router
    from .routes.device_settings import router as device_settings_router
    from .routes.hub import router as hub_router
    from .routes.phonelink import router as phonelink_router
    from .routes.plugins import router as plugins_router
    from .routes.prompts import router as prompts_router
    from .routes.rosters import router as rosters_router
    from .routes.teams import router as teams_router

    app.include_router(agents_router)
    app.include_router(agent_types_router)
    app.include_router(skills_router)
    app.include_router(device_settings_router)
    app.include_router(hub_router)
    app.include_router(phonelink_router)
    app.include_router(plugins_router)
    app.mount("/plugins/{plugin_id}/api", app.state.plugin_dispatcher)
    from .routes.voice import router as voice_router

    app.include_router(voice_router)
    app.include_router(prompts_router)
    app.include_router(rosters_router)
    app.include_router(media_router)
    app.include_router(artifacts_router)
    app.include_router(teams_router)

    from .routes.sidebar import router as sidebar_router
    from .routes.workspaces import router as workspaces_router

    app.include_router(sidebar_router)
    app.include_router(workspaces_router)

    from .routes.hub_ws import router as hub_ws_router

    app.include_router(hub_ws_router)

    from .routes.code import router as code_router

    app.include_router(code_router, dependencies=opens)

    from .routes.update import router as update_router

    app.include_router(update_router)

    @app.get("/health")
    async def health():
        return {"status": "healthy", "uptime": int(time.time() - _start_time)}


    @app.post("/handover")
    async def handover():
        """Flush persistent WebUI session metadata before an orderly restart."""
        store = app.state.handover_store
        count = store.prepare_handover() if store is not None else 0
        app.state.handover_prepared = True  # Stop Agents keeps agents across a restart
        return {"ok": True, "persistent_sessions": count}

    @app.get("/version")
    async def version():
        import sys
        from importlib.metadata import version as pkg_version

        def safe_ver(pkg: str) -> str:
            try:
                return pkg_version(pkg)
            except Exception:
                return "unknown"

        v = get_engine_runtime_version()
        return {
            "version": v,
            "engine": v,
            "kollabor_ai": safe_ver("kollabor-ai"),
            "kollabor_agent": safe_ver("kollabor-agent"),
            "kollabor_events": safe_ver("kollabor-events"),
            "python": sys.version.split()[0],
        }

    @app.get("/status")
    async def status():
        # The providers in use. An opened agent's profile is what presence says
        # until its daemon answers. MCP servers belong to each daemon: GET /sessions/{id}/mcp.
        providers = sorted(
            {getattr(s.profile, "provider", "") or "" for s in _sessions.values()} - {""}
        )

        return {
            "version": get_engine_runtime_version(),
            "sessions": len(_sessions),
            "uptime": int(time.time() - _start_time),
            "providers": providers,
            "session_ids": list(_sessions.keys()),
        }

    @app.get("/ready")
    async def ready():
        """Readiness check - verifies engine can handle requests."""
        checks: Dict[str, str] = {}

        # Check if any profiles are configured
        from kollabor_ai import ProfileManager

        profile_mgr = ProfileManager()
        profiles = profile_mgr.list_profiles()
        checks["profiles"] = "ok" if profiles else "none"

        # Check if we have sessions (optional)
        checks["sessions"] = "ok" if _sessions else "idle"

        # Verify at least one profile has configured credentials. Do not call
        # get_api_key(); that may read or migrate secrets in the OS keyring.
        api_check = "failed"
        for profile in profiles:
            if _profile_has_configured_api_credentials(profile):
                api_check = "ok"
                break
        checks["api_credentials"] = api_check

        # Ready if profiles exist AND at least one has valid credentials
        ready = checks["profiles"] == "ok" and checks["api_credentials"] == "ok"
        return {"ready": ready, "checks": checks}

    return app
