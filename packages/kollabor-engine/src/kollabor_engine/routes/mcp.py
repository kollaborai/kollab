"""MCP server management routes.

Provides endpoints for:
- Listing configured MCP servers (from global config)
- Adding/removing/updating server configurations
- Per-session MCP connection status
- Connecting/disconnecting servers for a session
- Listing tools from connected servers
"""

import asyncio
import json
import logging
import os
import re
import tempfile
from typing import Any, Dict
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, status  # type: ignore
from pydantic import BaseModel

from kollabor_agent.mcp_config_redaction import MASKED_QUERY, redact_url
from kollabor_agent.mcp_config_store import mcp_config_lock
from kollabor_agent.mcp_oauth import validate_client_metadata_url
from kollabor_agent.mcp_url_secret import MCPQueryStorageUnavailable, protect_url_query, redact_stored_query
from kollabor_config.config_utils import get_config_directory

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/mcp", tags=["mcp"])
_config_mutation_lock: asyncio.Lock | None = None
_config_mutation_lock_loop: asyncio.AbstractEventLoop | None = None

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
    env = result.get("env")
    if isinstance(env, dict):
        result["env"] = {key: _MASKED_SECRET for key in env}
    url = result.get("url")
    if isinstance(url, str):
        result["url"], has_userinfo = redact_url(url)
        if has_userinfo:
            result["url_requires_reentry"] = True
    return result


def _validate_definition(server: AddServerRequest | UpdateServerRequest) -> None:
    if server.type == "stdio":
        if server.client_metadata_url:
            raise HTTPException(status_code=400, detail="Client metadata is available only for HTTP servers")
        _validate_command(server.command)
        return
    if server.type != "http":
        raise HTTPException(status_code=400, detail="Unsupported MCP server type")
    try:
        parsed = urlsplit(server.url)
        if (
            parsed.scheme not in ("http", "https") or not parsed.hostname
            or parsed.username or parsed.password or parsed.fragment
        ):
            raise ValueError
        _ = parsed.port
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
            return json.load(f)  # type: ignore[no-any-return]
    except json.JSONDecodeError as e:
        raise HTTPException(status_code=500, detail=f"Invalid JSON in MCP config: {e}")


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


async def _mutate_mcp_config_off_thread(mutation):
    save_task = asyncio.create_task(asyncio.to_thread(_mutate_mcp_config, mutation))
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
    def mutate(config):
        servers = config.get("servers", {})

        if server_name not in servers:
            raise HTTPException(
                status_code=404,
                detail={
                    "error": "ServerNotFound",
                    "message": f"MCP server '{server_name}' not found",
                },
            )

        del servers[server_name]
        config["servers"] = servers

    async with _mutation_lock_for_current_loop():
        await _mutate_mcp_config_off_thread(mutate)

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

    def mutate(config):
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
        servers[server_name] = _definition(body, servers[server_name])
        config["servers"] = servers
        return servers[server_name]

    async with _mutation_lock_for_current_loop():
        saved = await _mutate_mcp_config_off_thread(mutate)

    return {"ok": True, "name": server_name, "config": _redact_server(saved)}
