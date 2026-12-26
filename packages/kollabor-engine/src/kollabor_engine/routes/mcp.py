"""MCP server management routes.

Provides endpoints for:
- Listing configured MCP servers (from global config)
- Adding/removing/updating server configurations
- Per-session MCP connection status
- Connecting/disconnecting servers for a session
- Listing tools from connected servers
"""

import asyncio
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import secrets
import tempfile
from contextlib import ExitStack
from typing import Any, Dict
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request, status  # type: ignore
from fastapi.responses import JSONResponse
from mcp.shared.auth import OAuthClientInformationFull
from pydantic import BaseModel

from kollabor_agent.mcp_config_redaction import MASKED_QUERY, redact_url
from kollabor_agent.mcp_config_store import mcp_config_lock
from kollabor_agent.mcp_connection_lease import (
    MCPConnectionBusy,
    MCPConnectionOwnershipChanged,
    MCPConnectionRegistry,
    MCPStoredCredentialsExist,
)
from kollabor_agent.mcp_oauth import validate_client_metadata_url, validate_client_registration
from kollabor_agent.mcp_oauth_storage import MCPTokenStorage
from kollabor_agent.mcp_url_secret import (
    MCPQueryStorageUnavailable,
    protect_url_query,
    redact_stored_query,
    resolve_url_query,
)
from kollabor_config.config_utils import get_config_directory
from kollabor_rpc.errors import RpcTimeoutError

from ..session_context import SESSION_READ_CONTEXT_SCOPE_KEY

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/mcp", tags=["mcp"])
_config_mutation_lock: asyncio.Lock | None = None
_config_mutation_lock_loop: asyncio.AbstractEventLoop | None = None
_revision_key = secrets.token_bytes(32)

# Global MCP config paths
GLOBAL_MCP_DIR = get_config_directory() / "mcp"
GLOBAL_MCP_CONFIG = GLOBAL_MCP_DIR / "mcp_settings.json"

# Shell metacharacter patterns that indicate command injection attempts
_SHELL_METACHAR_PATTERN = re.compile(r"[;&|`$()<>]")


def _validate_command(command: str) -> None:
    """Validate MCP server command string for safety.

    Args:
        command: Command string to validate.

    Raises:
        HTTPException: If command contains shell metacharacters.
    """
    if not command or not command.strip():
        raise HTTPException(status_code=400, detail="Command cannot be empty")

    # Check for shell metacharacters that could enable injection
    if _SHELL_METACHAR_PATTERN.search(command):
        raise HTTPException(
            status_code=400,
            detail="Command contains forbidden shell metacharacters: ; & | ` $ ( ) < >",
        )

    # Command must start with alphanumeric or slash (path)
    if not re.match(r"^[a-zA-Z0-9_/\-]", command):
        raise HTTPException(
            status_code=400,
            detail="Command must start with alphanumeric character, /, -, or _",
        )


class MCPServerConfig(BaseModel):
    """MCP server configuration model."""

    type: str = "stdio"
    command: str = ""
    url: str = ""
    client_metadata_url: str | None = None
    args: list[str] | None = None
    enabled: bool = True
    description: str = ""
    env: Dict[str, str] = {}


class AddServerRequest(BaseModel):
    """Request to add a new MCP server."""

    name: str
    type: str = "stdio"
    command: str = ""
    url: str = ""
    client_metadata_url: str | None = None
    args: list[str] | None = None
    enabled: bool = True
    description: str = ""
    env: Dict[str, str] = {}


class UpdateServerRequest(BaseModel):
    """Request to update an MCP server (name is in path)."""

    type: str = "stdio"
    command: str = ""
    url: str = ""
    client_metadata_url: str | None = None
    args: list[str] | None = None
    enabled: bool = True
    description: str = ""
    env: Dict[str, str] = {}


_MASKED_SECRET = MASKED_QUERY


def _redact_server(server: dict[str, Any]) -> dict[str, Any]:
    result = redact_stored_query(server)
    result["has_client_registration"] = bool(result.pop("client_registration_ref", None))
    result["connection_revision"] = _connection_revision(server)
    env = result.get("env")
    if isinstance(env, dict):
        result["env"] = {key: _MASKED_SECRET for key in env}
    url = result.get("url")
    if isinstance(url, str):
        result["url"], has_userinfo = redact_url(url)
        if has_userinfo:
            result["url_requires_reentry"] = True
    return result


def _connection_revision(server: dict[str, Any]) -> str:
    """Bind a pending edit to its current definition without revealing its contents."""
    payload = json.dumps(server, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    return hmac.new(_revision_key, payload, hashlib.sha256).hexdigest()


def _validate_http_url(url: str) -> None:
    parsed = urlsplit(url)
    if (
        parsed.scheme not in ("http", "https") or not parsed.hostname
        or parsed.username is not None or parsed.password is not None or parsed.fragment
    ):
        raise ValueError
    _ = parsed.port


def _validate_definition(server: AddServerRequest | UpdateServerRequest) -> None:
    if server.type == "stdio":
        if server.client_metadata_url:
            raise HTTPException(status_code=400, detail="Client metadata is available only for HTTP servers")
        _validate_command(server.command)
        return
    if server.type != "http":
        raise HTTPException(status_code=400, detail="Unsupported MCP server type")
    try:
        _validate_http_url(server.url)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid HTTP MCP server URL") from None
    if server.client_metadata_url:
        try:
            validate_client_metadata_url(server.client_metadata_url)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid MCP client metadata URL") from None


def _definition(server: AddServerRequest | UpdateServerRequest, old: dict[str, Any] | None = None) -> dict[str, Any]:
    previous_env = (old or {}).get("env", {})
    env = {
        key: previous_env[key] if value == _MASKED_SECRET and key in previous_env else value
        for key, value in server.env.items()
    }
    result = {
        "type": server.type,
        "enabled": server.enabled,
        "description": server.description,
        "env": env,
    }
    target = server.url if server.type == "http" else server.command
    if server.type != "http" and (old or {}).get("client_registration_ref"):
        raise HTTPException(status_code=409, detail="Remove the registered client before changing the transport")
    if server.type == "http":
        metadata_url = (server.client_metadata_url if "client_metadata_url" in server.model_fields_set
                        else (old or {}).get("client_metadata_url"))
        if metadata_url:
            try:
                validate_client_metadata_url(metadata_url)
            except ValueError:
                raise HTTPException(status_code=400, detail="Invalid MCP client metadata URL") from None
            result["client_metadata_url"] = metadata_url
        try:
            registration_ref = (old or {}).get("client_registration_ref")
            if registration_ref:
                old_url = resolve_url_query(old or {}).get("url")
                visible_old, has_userinfo = redact_url(old_url) if isinstance(old_url, str) else (None, True)
                try:
                    if not isinstance(old_url, str) or has_userinfo or target not in (old_url, visible_old):
                        raise ValueError
                    _validate_http_url(old_url)
                except ValueError:
                    raise HTTPException(
                        status_code=409, detail="Remove the registered client before changing the server URL"
                    ) from None
                if (old or {}).get("url_query_secret"):
                    target, ref = (old or {})["url"], (old or {})["url_query_secret"]
                else:
                    target, ref = protect_url_query(old_url, old)
                result["client_registration_ref"] = registration_ref
            else:
                target, ref = protect_url_query(target, old)
            if ref is not None:
                result["url_query_secret"] = ref
        except MCPQueryStorageUnavailable as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from None
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
    result["url" if server.type == "http" else "command"] = target
    if server.type == "stdio":
        args = server.args if server.args is not None else (old or {}).get("args")
        if args is not None:
            result["args"] = args
    return result


def _load_mcp_config() -> Dict[str, Any]:
    """Load global MCP config from file.

    Returns:
        Dict with "servers" key containing server configurations.
        Returns {"servers": {}} if file doesn't exist.

    Raises:
        HTTPException: If JSON is invalid.
    """
    if not GLOBAL_MCP_CONFIG.exists():
        return {"servers": {}}

    try:
        with open(GLOBAL_MCP_CONFIG, "r") as f:
            config = json.load(f)
    except json.JSONDecodeError as e:
        raise HTTPException(status_code=500, detail=f"Invalid JSON in MCP config: {e}")
    if not isinstance(config, dict):
        raise HTTPException(status_code=500, detail="Invalid MCP server settings")
    servers = config.get("servers", {})
    if not isinstance(servers, dict) or any(not isinstance(value, dict) for value in servers.values()):
        raise HTTPException(status_code=500, detail="Invalid MCP server settings")
    return config


def _save_mcp_config(config: Dict[str, Any]) -> None:
    """Save global MCP config atomically; caller holds the config lock.

    Uses write-to-temp + rename pattern for atomicity.
    Creates the directory if it doesn't exist.
    """
    GLOBAL_MCP_DIR.mkdir(parents=True, exist_ok=True)

    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", dir=GLOBAL_MCP_DIR, prefix=".mcp_settings_", suffix=".tmp", delete=False,
        ) as tmp_file:
            tmp_path = tmp_file.name
            json.dump(config, tmp_file, indent=2)
        os.replace(tmp_path, GLOBAL_MCP_CONFIG)
    except BaseException:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except FileNotFoundError:
                pass
        raise


def _mutate_mcp_config(mutation):
    with mcp_config_lock(GLOBAL_MCP_DIR):
        config = _load_mcp_config()
        result = mutation(config)
        _save_mcp_config(config)
        return result


def _mutate_mcp_config_guarded(mutation):
    with mcp_config_lock(GLOBAL_MCP_DIR), ExitStack() as guards:
        config = _load_mcp_config()
        result = mutation(config, guards)
        _save_mcp_config(config)
        return result


def _guard_definition_change(
    guards: ExitStack, server_name: str, old: Any, *, new_type: str | None = None, new_url: str | None = None,
) -> None:
    if not isinstance(old, dict) or old.get("type") != "http":
        return
    try:
        old_url = resolve_url_query(old).get("url")
        if not isinstance(old_url, str) or not old_url:
            raise ValueError
        if new_type == "http" and new_url in (old_url, redact_url(old_url)[0]):
            return
        registry = MCPConnectionRegistry(get_config_directory() / "oauth", server_name, old_url)
        guards.enter_context(registry.try_definition_change())
        if registry.credentials_may_exist():
            raise MCPStoredCredentialsExist
    except MCPConnectionBusy:
        raise HTTPException(
            status_code=409, detail="Disconnect active MCP sessions before changing the server"
        ) from None
    except MCPConnectionOwnershipChanged:
        raise HTTPException(status_code=503, detail="MCP credential ownership changed") from None
    except MCPStoredCredentialsExist:
        raise HTTPException(status_code=409, detail="Remove the saved MCP sign-in before changing the server") from None
    except MCPQueryStorageUnavailable:
        raise HTTPException(status_code=503, detail="The secure MCP URL query is unavailable") from None
    except (OSError, ValueError, RuntimeError):
        raise HTTPException(status_code=503, detail="MCP connection coordination is unavailable") from None


async def _run_mcp_operation_off_thread(operation):
    save_task = asyncio.create_task(asyncio.to_thread(operation))
    try:
        return await asyncio.shield(save_task)
    except asyncio.CancelledError:
        while not save_task.done():
            try:
                await asyncio.shield(save_task)
            except asyncio.CancelledError:
                continue
            except Exception:
                break
        try:
            save_task.result()
        except Exception:
            logger.exception("MCP config save failed while request was cancelled")
        raise


async def _mutate_mcp_config_off_thread(mutation):
    return await _run_mcp_operation_off_thread(lambda: _mutate_mcp_config(mutation))


def _mutation_lock_for_current_loop() -> asyncio.Lock:
    global _config_mutation_lock, _config_mutation_lock_loop

    loop = asyncio.get_running_loop()
    if _config_mutation_lock_loop is not loop:
        if _config_mutation_lock is not None and _config_mutation_lock.locked():
            raise RuntimeError("MCP config mutation is active on another event loop")
        _config_mutation_lock = asyncio.Lock()
        _config_mutation_lock_loop = loop
    assert _config_mutation_lock is not None
    return _config_mutation_lock


@router.get("/servers")
async def list_servers() -> Dict[str, Any]:
    """List all configured MCP servers from global config.

    Returns a read-only view of configured servers, NOT connection status.
    Connection status is per-session and available via GET /sessions/{id}/mcp
    """
    config = await asyncio.to_thread(_load_mcp_config)
    servers = config.get("servers", {})

    enabled_count = sum(1 for s in servers.values() if s.get("enabled", True))

    return {
        "servers": {name: _redact_server(server) for name, server in servers.items()},
        "total": len(servers),
        "enabled": enabled_count,
    }


@router.post("/servers", status_code=status.HTTP_201_CREATED)
async def add_server(body: AddServerRequest) -> Dict[str, Any]:
    """Add a new MCP server configuration to global config.

    Args:
        body: Server configuration with name and connection details.

    Returns:
        Created server configuration.

    Raises:
        HTTPException 409: If server name already exists.
        HTTPException 400: If type is not 'stdio' or command is invalid.
    """
    # Validate command for safety
    _validate_definition(body)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", body.name):
        raise HTTPException(status_code=400, detail="Invalid MCP server name")

    def mutate(config):
        servers = config.get("servers", {})

        if body.name in servers:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "error": "ServerAlreadyExists",
                    "message": f"MCP server '{body.name}' already exists",
                    "suggestion": "Use PUT /mcp/servers/{name} to update",
                },
            )

        # Validate type
        servers[body.name] = _definition(body)
        config["servers"] = servers
        return servers[body.name]

    async with _mutation_lock_for_current_loop():
        saved = await _mutate_mcp_config_off_thread(mutate)

    return {
        "ok": True,
        "name": body.name,
        "config": _redact_server(saved),
        "file": str(GLOBAL_MCP_CONFIG),
    }


def _require_local_credential_request(
    request: Request, detail: str = "Set up the client registration on the computer running Kollab.",
) -> None:
    try:
        client = request.client
        if client is None:
            raise ValueError
        address = ipaddress.ip_address(client.host.split("%", 1)[0])
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
            address = address.ipv4_mapped
        local = address.is_loopback
    except ValueError:
        local = False
    if (
        not local
        or any(value.strip() == "1" for value in request.headers.getlist("x-kollab-plugin-remote"))
        or request.scope.get("state", {}).get(SESSION_READ_CONTEXT_SCOPE_KEY) is not None
    ):
        raise HTTPException(
            status_code=403,
            detail=detail,
            headers={"Cache-Control": "no-store"},
        )


@router.put("/servers/{server_name}/client-registration")
async def set_client_registration(server_name: str, request: Request) -> JSONResponse:
    """Store a client registration without echoing submitted values."""
    _require_local_credential_request(request)

    def invalid_json_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError
            result[key] = value
        return result

    def invalid_constant(_value):
        raise ValueError

    try:
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > 16384:
                raise ValueError
            body.extend(chunk)
        data = json.loads(body, object_pairs_hook=invalid_json_pairs, parse_constant=invalid_constant)
        allowed = {"revision", "issuer", "client_id", "client_secret", "token_endpoint_auth_method",
                   "client_secret_expires_at", "redirect_uris"}
        if (not isinstance(data, dict) or set(data) - allowed
                or not isinstance(data.get("revision"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", data["revision"])
                or not isinstance(data.get("issuer"), str)
                or not isinstance(data.get("client_id"), str)
                or not isinstance(data.get("token_endpoint_auth_method"), str)
                or (data.get("client_secret") is not None and not isinstance(data["client_secret"], str))
                or (data.get("client_secret_expires_at") is not None
                    and type(data["client_secret_expires_at"]) is not int)
                or (data.get("redirect_uris") is not None
                    and (not isinstance(data["redirect_uris"], list)
                         or any(not isinstance(uri, str) for uri in data["redirect_uris"])))):
            raise ValueError
        client = OAuthClientInformationFull.model_validate(
            {key: value for key, value in data.items() if key != "revision"}
        )
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise HTTPException(
            status_code=400, detail="Invalid MCP client registration", headers={"Cache-Control": "no-store"}
        ) from None

    def mutate(config):
        servers = config.get("servers", {})
        server = servers.get(server_name) if isinstance(servers, dict) else None
        if not isinstance(server, dict) or server.get("type") != "http":
            raise HTTPException(status_code=404, detail="Remote MCP server is not configured")
        if not hmac.compare_digest(data["revision"], _connection_revision(server)):
            raise HTTPException(status_code=409, detail="MCP server settings changed. Reload and try again.")
        try:
            resolved = resolve_url_query(server)
            url = resolved.get("url")
            if not isinstance(url, str):
                raise ValueError
            _validate_http_url(url)
            validate_client_registration(client, url)
            storage = MCPTokenStorage(server_name, url)

            async def save_registration():
                registry = MCPConnectionRegistry(get_config_directory() / "oauth", server_name, url)
                async with registry.connection():
                    lease = storage.lease()
                    await asyncio.wait_for(lease.__aenter__(), timeout=2)
                    try:
                        return await storage.save_registration(client)
                    finally:
                        await lease.__aexit__(None, None, None)

            reference = asyncio.run(save_registration())
        except MCPQueryStorageUnavailable:
            raise HTTPException(status_code=503, detail="MCP credential storage is unavailable") from None
        except MCPConnectionBusy:
            raise HTTPException(status_code=409, detail="MCP sign-in is busy. Try again after it finishes.") from None
        except MCPConnectionOwnershipChanged:
            raise HTTPException(status_code=503, detail="MCP credential ownership changed") from None
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid MCP client registration") from None
        except TimeoutError:
            raise HTTPException(status_code=409, detail="MCP sign-in is busy. Try again after it finishes.") from None
        except Exception:
            raise HTTPException(status_code=503, detail="MCP credential storage is unavailable") from None
        updated = {**server, "client_registration_ref": reference}
        servers[server_name] = updated
        config["servers"] = servers
        return updated

    try:
        async with _mutation_lock_for_current_loop():
            saved = await _mutate_mcp_config_off_thread(mutate)
    except HTTPException as exc:
        exc.headers = {**(exc.headers or {}), "Cache-Control": "no-store"}
        raise
    return JSONResponse({"ok": True, "config": _redact_server(saved)}, headers={"Cache-Control": "no-store"})


@router.post("/servers/{server_name}/forget-authorization")
async def forget_authorization(server_name: str, request: Request) -> JSONResponse:
    """Experimental local-only removal; not yet a user-facing feature."""
    _require_local_credential_request(request, "Remove sign-in on the computer running Kollab.")
    if os.environ.get("KOLLAB_MCP_FORGET_EXPERIMENTAL") != "1":
        raise HTTPException(status_code=404, detail="Not found", headers={"Cache-Control": "no-store"})

    def pairs_without_duplicates(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError
            result[key] = value
        return result

    try:
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > 512:
                raise ValueError
            body.extend(chunk)
        data = json.loads(body, object_pairs_hook=pairs_without_duplicates)
        if (not isinstance(data, dict) or set(data) != {"revision"}
                or not isinstance(data["revision"], str)
                or not re.fullmatch(r"[0-9a-f]{64}", data["revision"])):
            raise ValueError
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise HTTPException(
            status_code=400, detail="Invalid MCP removal request", headers={"Cache-Control": "no-store"}
        ) from None

    def checked_server():
        config = _load_mcp_config()
        servers = config.get("servers", {})
        server = servers.get(server_name) if isinstance(servers, dict) else None
        if not isinstance(server, dict) or server.get("type") != "http":
            raise HTTPException(status_code=404, detail="Remote MCP server is not configured")
        if not hmac.compare_digest(data["revision"], _connection_revision(server)):
            raise HTTPException(status_code=409, detail="MCP server settings changed. Reload and try again.")
        url = resolve_url_query(server).get("url")
        if not isinstance(url, str) or not url:
            raise ValueError("MCP server identity is unavailable")
        return config, servers, server, url

    def prepare():
        with mcp_config_lock(GLOBAL_MCP_DIR):
            return checked_server()[3]

    def remove(expected_url):
        from kollabor_agent.mcp_oauth_storage import delete_credential_checked

        with mcp_config_lock(GLOBAL_MCP_DIR):
            config, servers, server, url = checked_server()
            if not hmac.compare_digest(url.encode("utf-8"), expected_url.encode("utf-8")):
                raise HTTPException(status_code=409, detail="MCP server settings changed. Reload and try again.")
            storage = MCPTokenStorage(server_name, url)
            asyncio.run(storage.forget(delete_credential_checked, lease_timeout=2))
            updated = {key: value for key, value in server.items() if key != "client_registration_ref"}
            servers[server_name] = updated
            _save_mcp_config(config)
            MCPConnectionRegistry(get_config_directory() / "oauth", server_name, url).mark_credentials_clean()
            return updated

    async def drain_sessions(operation_id, identity, scope):
        from ..server import get_session_registry

        sessions = get_session_registry()
        for session_id, session in list(sessions.items()):
            if getattr(session, "device", None):
                continue
            if not await asyncio.to_thread(lambda: session.alive):
                continue
            async with session._mcp_lock:
                if sessions.get(session_id) is not session or getattr(session, "device", None):
                    raise ValueError("MCP session changed during removal")
                daemon = session.daemon
                state = session.state
                if daemon is None or daemon.state is not state:
                    raise ValueError("MCP session stop is unconfirmed")
                image = getattr(daemon, "_daemon_image", None)
                pid = getattr(daemon, "pid", None)
                started = getattr(daemon, "process_started_at", None)
                result = await state.disconnect_mcp_identity(server_name, identity, scope, operation_id)
                if (result not in ("stopped", "unrelated") or sessions.get(session_id) is not session
                        or getattr(session, "device", None) or session.daemon is not daemon or daemon.state is not state
                        or getattr(daemon, "_daemon_image", None) != image or getattr(daemon, "pid", None) != pid
                        or getattr(daemon, "process_started_at", None) != started):
                    raise ValueError("MCP session stop is unconfirmed")
                if result == "stopped":
                    session.mcp_server_names = [name for name in session.mcp_server_names or [] if name != server_name]

    try:
        async with _mutation_lock_for_current_loop():
            url = await _run_mcp_operation_off_thread(prepare)
            registry = MCPConnectionRegistry(get_config_directory() / "oauth", server_name, url)

            async def drain(operation_id):
                info = await asyncio.to_thread(registry._root.lstat)
                if not info.st_ino:
                    raise ValueError("MCP credential ownership is unavailable")
                await drain_sessions(operation_id, MCPTokenStorage._identity(server_name, url),
                                     f"{info.st_dev}:{info.st_ino}")

            async with registry.forget_guard(drain=drain, wait=False):
                saved = await _run_mcp_operation_off_thread(lambda: remove(url))
    except HTTPException as exc:
        exc.headers = {**(exc.headers or {}), "Cache-Control": "no-store"}
        raise
    except (MCPConnectionBusy, TimeoutError):
        raise HTTPException(status_code=409, detail="Disconnect active MCP sessions before removing sign-in",
                            headers={"Cache-Control": "no-store"}) from None
    except RpcTimeoutError:
        raise HTTPException(status_code=409, detail="MCP session stop could not be confirmed",
                            headers={"Cache-Control": "no-store"}) from None
    except MCPConnectionOwnershipChanged:
        raise HTTPException(status_code=503, detail="MCP credential ownership changed",
                            headers={"Cache-Control": "no-store"}) from None
    except Exception:
        raise HTTPException(status_code=503, detail="MCP credentials could not be removed",
                            headers={"Cache-Control": "no-store"}) from None
    return JSONResponse({"ok": True, "config": _redact_server(saved)}, headers={"Cache-Control": "no-store"})


@router.delete("/servers/{server_name}")
async def remove_server(server_name: str) -> Dict[str, Any]:
    """Remove an MCP server configuration from global config.

    Note: This does NOT affect active sessions - they retain their
    connections until shutdown.

    Args:
        server_name: Name of server to remove.

    Returns:
        Confirmation of removal.

    Raises:
        HTTPException 404: If server not found.
    """
    def mutate(config, guards):
        servers = config.get("servers", {})

        if server_name not in servers:
            raise HTTPException(
                status_code=404,
                detail={
                    "error": "ServerNotFound",
                    "message": f"MCP server '{server_name}' not found",
                },
            )

        if isinstance(servers[server_name], dict) and servers[server_name].get("client_registration_ref"):
            raise HTTPException(status_code=409, detail="Remove the registered client before deleting the server")

        _guard_definition_change(guards, server_name, servers[server_name])
        del servers[server_name]
        config["servers"] = servers

    async with _mutation_lock_for_current_loop():
        await _run_mcp_operation_off_thread(lambda: _mutate_mcp_config_guarded(mutate))

    return {
        "ok": True,
        "name": server_name,
        "file": str(GLOBAL_MCP_CONFIG),
        "note": "Active sessions retain connection until shutdown",
    }


@router.put("/servers/{server_name}")
async def update_server(server_name: str, body: UpdateServerRequest) -> Dict[str, Any]:
    """Update an existing MCP server configuration.

    All fields are required in the request body.

    Args:
        server_name: Name of server to update.
        body: New configuration values (all fields required).

    Returns:
        Updated server configuration.

    Raises:
        HTTPException 404: If server not found.
        HTTPException 400: If command is invalid.
    """
    # Validate command for safety
    _validate_definition(body)

    def mutate(config, guards):
        servers = config.get("servers", {})

        if server_name not in servers:
            raise HTTPException(
                status_code=404,
                detail={
                    "error": "ServerNotFound",
                    "message": f"MCP server '{server_name}' not found",
                },
            )

        # Merge with existing config, update provided fields
        _guard_definition_change(guards, server_name, servers[server_name], new_type=body.type, new_url=body.url)
        servers[server_name] = _definition(body, servers[server_name])
        config["servers"] = servers
        return servers[server_name]

    async with _mutation_lock_for_current_loop():
        saved = await _run_mcp_operation_off_thread(lambda: _mutate_mcp_config_guarded(mutate))

    return {"ok": True, "name": server_name, "config": _redact_server(saved)}
