"""MCP (Model Context Protocol) integration for LLM core service.

Provides integration with MCP servers for tool discovery and execution,
enabling the LLM to interact with external tools and services.

Uses SDK clients for local stdio and remote Streamable HTTP discovery,
tool calls, and server resources and prompts.
"""

import asyncio
import copy
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import shlex
import shutil
import stat
import subprocess
import threading
import unicodedata
import weakref
from contextlib import nullcontext, suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional
from urllib.parse import parse_qs, urlsplit

import httpx2
from mcp import types as mcp_types

from kollabor_config import private_fs
from kollabor_config.config_utils import (
    get_config_directory,
    get_config_directory_candidates,
    get_local_config_directory,
)
from kollabor_events.models import EventType

from .mcp_command import split_command
from .mcp_connection_lease import (
    MCP_OWNERSHIP_CHANGED_MESSAGE,
    MCPConnectionBusy,
    MCPConnectionLease,
    MCPConnectionOwnershipChanged,
    MCPConnectionRegistry,
)
from .mcp_elicitation import MCPElicitationBroker
from .mcp_http import MCPHttpConnection
from .mcp_identity import MCPIdentityIndex, canonical_mcp_name, make_canonical_mcp_name, resolve_mcp_name
from .mcp_mutation_tracking import MCPMutationTracker, MCPTrackedDict, MCPTrackedSettings
from .mcp_oauth import (
    InvalidRemoteMCPCallback,
    MCPAuthorization,
    validate_client_metadata_url,
    validate_remote_callback_uri,
)
from .mcp_oauth_callback import MCPLoopbackCallback
from .mcp_oauth_storage import MCPTokenStorage
from .mcp_stdio_client import MCPServerConnection
from .mcp_url_secret import MCPQueryStorageUnavailable, resolve_url_query
from .runtime import get_agent_tool_scope, room_reply_allowed_by_run

if TYPE_CHECKING:
    from kollabor_events.bus import EventBus

logger = logging.getLogger(__name__)


def _safe_mcp_name(value: Any) -> bool:
    return (
        isinstance(value, str) and 0 < len(value) <= 4096
        and not any(unicodedata.category(char) in {"Cc", "Cf", "Cs"} for char in value)
    )


def _mcp_tool_id(server: str, endpoint: str, name: str) -> str:
    """Give a tool a stable provider-safe identity tied to its server."""
    digest = hashlib.sha256(f"{server}\0{endpoint}\0{name}".encode()).hexdigest()[:20]
    readable = re.sub(r"[^A-Za-z0-9_-]", "_", name)[:38] or "tool"
    return f"mcp_{digest}_{readable}"


def _tool_monitor_lost(connection: Any) -> bool:
    return (
        getattr(connection, "change_notifications_available", None) is False
        and getattr(connection, "tool_notifications_required", True)
    )


def _get_loop():
    """Return the running event loop, or create one if none is running."""
    try:
        return asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.new_event_loop()


def _normalize_mcp_input_schema(input_schema: Any) -> Optional[Dict[str, Any]]:
    """Return a provider-safe object schema, or ``None`` for malformed input."""
    if input_schema is None:
        return {"type": "object", "properties": {}, "required": []}
    if not isinstance(input_schema, dict):
        return None

    schema = dict(input_schema)
    schema_type = schema.get("type")
    if schema_type is None:
        schema["type"] = "object"
    elif schema_type != "object":
        return None

    properties = schema.get("properties", {})
    if properties is None:
        properties = {}
    if not isinstance(properties, dict):
        return None
    if any(
        not isinstance(name, str) or not isinstance(property_schema, dict)
        for name, property_schema in properties.items()
    ):
        return None
    schema["properties"] = properties

    required = schema.get("required", [])
    if required is None:
        required = []
    if not isinstance(required, list):
        return None
    if any(
        not isinstance(name, str) or name not in properties for name in required
    ):
        return None
    schema["required"] = required
    return schema


_NO_PROGRAM = "Its settings do not name a program that Kollab can start."
_CANCELLED = "The start was cancelled."
_STOPPED = "It started, but then it stopped."


@dataclass
class _RemoteAuthorizationFence:
    server: str | None
    owner: weakref.ReferenceType
    loop: asyncio.AbstractEventLoop
    endpoint_identity: str | None = None
    task: asyncio.Task | None = None
    abandoned: bool = False
    cleanup_lock: asyncio.Lock = field(default_factory=asyncio.Lock)


# The integration can be replaced without restarting the daemon. Fences must
# survive that replacement and are retained for the lifetime of this process.
_REMOTE_AUTH_FENCES: dict[str, _RemoteAuthorizationFence] = {}
_REMOTE_AUTH_FENCES_LOCK = threading.Lock()
_MCP_RECOVERY_IDENTITY_KEY = secrets.token_bytes(32)


def _mcp_recovery_endpoint_identity(url: str) -> str:
    """Identify an effective endpoint without disclosing a secret query."""
    try:
        canonical = str(httpx2.URL(url)).encode("ascii")
    except (TypeError, ValueError, UnicodeError):
        raise ValueError("MCP server identity is unavailable") from None
    return hmac.new(_MCP_RECOVERY_IDENTITY_KEY, b"kollab-mcp-endpoint\0" + canonical, hashlib.sha256).hexdigest()


class MCPIntegration:
    """MCP server and tool integration.

    Manages discovery, registration, and execution of MCP tools,
    bridging external services with the LLM core service.

    Uses proper MCP JSON-RPC protocol for server communication.
    """

    def __init__(
        self,
        event_bus: Optional["EventBus"] = None,
        workspace: Optional[str | Path] = None,
        user_token: Optional[str] = None,
        session_id: str = "",
        agent_manager: Any = None,
    ):
        """Initialize MCP integration.

        Args:
            event_bus: Optional event bus for emitting MCP lifecycle events
            workspace: Base workspace for local config, discovery, and server cwd
            user_token: Session JWT to inject as MENTIKO_SESSION_TOKEN into MCP subprocess env
            session_id: Engine session ID to inject as MENTIKO_SESSION_ID into MCP subprocess env
            agent_manager: Optional agent manager for bundle-scoped built-in tools
        """
        self.mcp_servers: Dict[str, Dict[str, Any]] = {}
        # What this session decided, on top of the configuration: a server is on or off, or a client brought it.
        self._mcp_mutations = MCPMutationTracker()
        self.session_servers: Dict[str, Dict[str, Any]] = MCPTrackedSettings(self._mcp_mutations.mark)
        self.tool_registry: Dict[str, Dict[str, Any]] = {}
        self.server_connections: Dict[str, MCPServerConnection | MCPHttpConnection] = MCPTrackedDict(
            self._mcp_mutations.mark
        )
        self.server_errors: Dict[str, str] = {}
        self._pending_mcp_cleanup: Dict[str, MCPServerConnection | MCPHttpConnection] = {}
        self._pending_mcp_revocations: set[str] = set()
        self._servers_with_dynamic_grants: set[str] = set()
        self._oauth_attempts: Dict[str, tuple[str, MCPAuthorization, asyncio.Task]] = {}
        self._remote_oauth_attempts: set[str] = set()
        self._oauth_callbacks: Dict[str, MCPLoopbackCallback] = {}
        self._oauth_results: Dict[str, tuple[str, str]] = {}
        self.elicitation_broker = MCPElicitationBroker()
        self.start_errors: Dict[str, str] = {}
        # Connections are tracked while they are being established as well as
        # after they are registered.  ESC cancellation must be able to close a
        # server that is still blocked in initialize/tools-list.
        self._active_connections: set[MCPServerConnection | MCPHttpConnection] = set()
        self._server_connection_locks: dict[str, asyncio.Lock] = {}
        self._reload_lock = asyncio.Lock()
        self._connection_generation = 0
        self._cancel_requested = False
        self.event_bus = event_bus
        self.user_token = user_token
        self.session_id = session_id
        self._agent_manager = agent_manager
        self._run_tools: Optional[List[str]] = None
        self.workspace = Path(workspace).expanduser().resolve() if workspace else Path.cwd().resolve()

        # MCP configuration directories (local project first, then global)
        self.local_mcp_dirs = [
            get_local_config_directory(self.workspace) / "mcp",
        ]
        self.global_mcp_dirs = [
            directory / "mcp" for directory in get_config_directory_candidates()
        ]

        # Load from both local and global configs
        self._load_mcp_config()

        logger.info("MCP Integration initialized")

    def _mcp_enabled(self) -> bool:
        """Return whether MCP is enabled for this process.

        The application applies launch-only overrides to the in-memory config
        dictionary carried by the event bus.  Reading that shared dictionary
        here keeps discovery, schema exposure, reloads, and execution behind
        the same switch without persisting the override.
        """
        config = getattr(self.event_bus, "config", None)
        if isinstance(config, dict):
            plugins = config.get("plugins", {})
            if isinstance(plugins, dict):
                mcp = plugins.get("mcp", {})
                if isinstance(mcp, dict) and "enabled" in mcp:
                    return bool(mcp["enabled"])
        return True

    def _load_mcp_config(self):
        """Load MCP configuration from Kollab config directories."""
        # Load from global config first (lower priority)
        for mcp_dir in self.global_mcp_dirs:
            self._load_config_from_dir(mcp_dir, "global")

        # Load from local config second (higher priority, can override)
        for mcp_dir in self.local_mcp_dirs:
            self._load_config_from_dir(mcp_dir, "local")

        logger.info(f"Loaded {len(self.mcp_servers)} total MCP server configurations")

    def configured_server(self, name: str) -> Optional[Dict[str, Any]]:
        """A server as the configuration files hold it now.

        One that _load_mcp_config leaves out counts too, so that its start can say what is wrong.
        """
        server = None
        for mcp_dir in [*self.global_mcp_dirs, *self.local_mcp_dirs]:  # the project's own comes last and wins
            found = None
            present = False
            with suppress(OSError, ValueError, AttributeError):
                servers = json.loads((mcp_dir / "mcp_settings.json").read_text()).get("servers", {})
                if isinstance(servers, dict) and name in servers:
                    present = True
                    found = servers[name]
            if present and not isinstance(found, dict):
                server = {}
            if isinstance(found, dict):
                try:
                    server = resolve_url_query(found)
                except MCPQueryStorageUnavailable:
                    self.server_errors[name] = "secure_url_query_unavailable"
                    raise
        return server

    def apply_session_servers(self) -> None:
        """Put what this session decided on top of the configuration."""
        for name, own in self.session_servers.items():
            self.mcp_servers[name] = {**(self.mcp_servers.get(name) or self.configured_server(name) or {}), **own}

    def _validate_server_config(
        self, server_name: str, config: Dict[str, Any]
    ) -> List[str]:
        """Validate MCP server configuration.

        Args:
            server_name: Name of the server for error messages
            config: Server configuration dictionary

        Returns:
            List of error messages (empty if valid)
        """
        errors = []

        # Check required fields
        if "type" not in config:
            errors.append(f"{server_name}: Missing 'type' field")
        elif config["type"] not in ("stdio", "http"):
            errors.append(f"{server_name}: Invalid server type")

        if config.get("type") == "http":
            url = config.get("url")
            try:
                parsed = urlsplit(url) if isinstance(url, str) else None
                if (
                    not parsed or parsed.scheme not in ("http", "https")
                    or not parsed.hostname or parsed.username is not None or parsed.password is not None
                    or parsed.fragment
                ):
                    raise ValueError
                _ = parsed.port
            except ValueError:
                errors.append(f"{server_name}: Invalid HTTP MCP server URL")
            metadata_url = config.get("client_metadata_url")
            if metadata_url is not None:
                try:
                    validate_client_metadata_url(metadata_url)
                except ValueError:
                    errors.append(f"{server_name}: Invalid MCP client metadata URL")
        elif (
            "command" not in config
            or not isinstance(config["command"], str)
            or not config["command"].strip()
        ):
            errors.append(f"{server_name}: Missing or empty 'command' field")
        else:
            # Validate command exists
            command = config["command"]
            try:
                # Extract the command executable (first word before any args)
                cmd_parts = split_command(command)
                if cmd_parts:
                    executable = cmd_parts[0]
                    # Check if executable exists in PATH
                    if not shutil.which(executable):
                        errors.append(
                            f"{server_name}: Command {executable!r} not found in PATH. "
                            f"Ensure the MCP server is installed and accessible."
                        )
            except ValueError as e:
                errors.append(f"{server_name}: Invalid command format: {e}")

        if config.get("type") == "stdio" and config.get("client_metadata_url"):
            errors.append(f"{server_name}: Client metadata is available only for HTTP servers")

        if "args" in config and (
            not isinstance(config["args"], list)
            or any(not isinstance(arg, str) for arg in config["args"])
        ):
            errors.append(f"{server_name}: 'args' field must be an array of strings")

        # Check optional field types
        if "enabled" in config and not isinstance(config["enabled"], bool):
            errors.append(
                f"{server_name}: 'enabled' field must be boolean (true/false)"
            )

        if "env" in config and not isinstance(config["env"], dict):
            errors.append(f"{server_name}: 'env' field must be an object")

        return errors

    @staticmethod
    def _settings_error(config: Dict[str, Any]) -> str:
        """Why Kollab does not start a server with these settings, for a person. Empty when it does."""
        if config.get("type") == "http":
            url = config.get("url")
            try:
                parsed = urlsplit(url) if isinstance(url, str) else None
                if (not parsed or parsed.scheme not in ("http", "https") or not parsed.hostname
                        or parsed.username is not None or parsed.password is not None or parsed.fragment):
                    raise ValueError
                _ = parsed.port
                metadata_url = config.get("client_metadata_url")
                if metadata_url is not None:
                    try:
                        validate_client_metadata_url(metadata_url)
                    except ValueError:
                        return "Its client metadata URL is invalid."
                return ""
            except ValueError:
                return "Its settings do not name a valid server URL."
        command, args = config.get("command"), config.get("args", [])
        if config.get("type") != "stdio" or not isinstance(command, str) or not command.strip():
            return _NO_PROGRAM
        if not isinstance(args, list) or any(not isinstance(arg, str) for arg in args):
            return "Its arguments are not a list of texts."
        if not isinstance(config.get("env", {}), dict):
            return "Its environment variables are not names with values."
        try:
            parts = split_command(command)
            if not parts or not parts[0].strip():
                return _NO_PROGRAM
        except ValueError:
            pass  # The connection reports a cut-off command.
        return ""

    @staticmethod
    def _command_from_config(config: Dict[str, Any]) -> Optional[str]:
        """Build the command line used to launch a configured MCP server.

        Older configs put executable arguments directly in ``command`` while
        newer configs keep them in an ``args`` array. Preserve the old form
        and append the new form with shell-safe quoting so the subprocess
        launcher receives both.
        """
        command = config.get("command")
        if not isinstance(command, str) or not command.strip():
            return None

        command = command.strip()
        args = config.get("args")
        if args is None or args == []:
            return command
        if not isinstance(args, list) or any(not isinstance(arg, str) for arg in args):
            return None

        try:
            command_parts = split_command(command)
        except ValueError:
            return command  # the start fails on it and says why
        # Windows quotes for split_command's Windows mode (#428); POSIX keeps shlex.
        join = subprocess.list2cmdline if os.name == "nt" else shlex.join
        return join([*command_parts, *args])

    def _load_config_from_dir(self, config_dir: Path, config_type: str):
        """Load MCP config from a specific directory.

        Args:
            config_dir: Directory to load config from
            config_type: Type of config (local/global) for logging
        """
        try:
            mcp_settings = config_dir / "mcp_settings.json"
            if mcp_settings.exists():
                with open(mcp_settings, "r") as f:
                    config = json.load(f)
                    servers = config.get("servers", {})

                    # Validate each server config before loading
                    valid_servers = {}
                    validation_errors = []
                    for server_name, server_config in servers.items():
                        if not _safe_mcp_name(server_name):
                            validation_errors.append("MCP server has an unsafe name")
                            logger.warning("MCP config contains an unsafe server name; server skipped")
                            continue
                        if not isinstance(server_config, dict):
                            self.mcp_servers.pop(server_name, None)
                            validation_errors.append("MCP server definition is invalid")
                            logger.warning("MCP server %s has an invalid definition; server skipped", server_name)
                            continue
                        try:
                            server_config = resolve_url_query(server_config)
                        except MCPQueryStorageUnavailable:
                            self.mcp_servers.pop(server_name, None)
                            getattr(self, "session_servers", {}).pop(server_name, None)
                            getattr(self, "server_errors", {})[server_name] = "secure_url_query_unavailable"
                            validation_errors.append("MCP server secure URL query is unavailable")
                            logger.warning("MCP server %s secure URL query is unavailable", server_name)
                            continue
                        errors = self._validate_server_config(
                            server_name, server_config
                        )
                        if errors:
                            self.mcp_servers.pop(server_name, None)
                            validation_errors.extend(errors)
                            for error in errors:
                                logger.warning(f"MCP config error: {error}")
                            # Skip invalid servers
                            logger.warning(
                                f"MCP server '{server_name}' skipped due to validation errors"
                            )
                        else:
                            valid_servers[server_name] = server_config
                            errors_by_server = getattr(self, "server_errors", {})
                            if errors_by_server.get(server_name) == "secure_url_query_unavailable":
                                errors_by_server.pop(server_name, None)

                    # Only load valid servers
                    self.mcp_servers.update(valid_servers)
                    loaded_count = len(valid_servers)
                    skipped_count = len(servers) - loaded_count

                    if skipped_count > 0:
                        logger.warning(
                            f"Loaded {loaded_count} valid MCP servers from {config_type} config "
                            f"({skipped_count} skipped due to errors)"
                        )
                    else:
                        logger.info(
                            f"Loaded {loaded_count} MCP servers from {config_type} config"
                        )
        except json.JSONDecodeError as e:
            error_msg = f"Invalid JSON in {config_type} MCP config: {e}"
            logger.error(error_msg)
            logger.error(f"Config file: {config_dir / 'mcp_settings.json'}")
            logger.error(
                f"Hint: Run: python -m json.tool {config_dir / 'mcp_settings.json'}"
            )
        except Exception as e:
            logger.warning(f"Failed to load {config_type} MCP config: {e}")

    async def discover_mcp_servers(self) -> Dict[str, Any]:
        """Auto-discover available MCP servers and their tools.

        Connects to each configured stdio server using MCP protocol,
        initializes it, and queries available tools.

        Returns:
            Dictionary of discovered MCP servers and their capabilities
        """
        generation = getattr(self, "_connection_generation", 0)
        if not self._mcp_enabled():
            logger.info("MCP disabled for this process; skipping discovery")
            return {}

        if getattr(self, "_cancel_requested", False):
            logger.info("MCP discovery cancelled before it started")
            return {}

        # Emit discovery start event
        if self.event_bus:
            await self.event_bus.emit_with_hooks(
                EventType.MCP_SERVER_DISCOVER,
                {"server_count": len(self.mcp_servers)},
                source="mcp_integration",
            )

        discovered: Dict[str, Any] = {}

        # Check for local MCP servers (manifest-based)
        await self._discover_local_servers(discovered)

        # Connect to discovered local servers
        for server_name, server_info in list(discovered.items()):
            if getattr(self, "_cancel_requested", False) or generation != getattr(self, "_connection_generation", 0):
                logger.info("MCP discovery cancelled while connecting local servers")
                break
            if server_info.get("status") == "local":
                # Extract command from manifest
                manifest = server_info.get("manifest", {})
                command = self._command_from_config(manifest)

                if command:
                    # Connect and register tools
                    tools = await self._connect_and_list_tools(server_name, command, expected_generation=generation)
                    connection = self.server_connections.get(server_name)
                    active = bool(connection and connection.initialized)
                    # Update server info with connection results
                    discovered[server_name] = {
                        "name": server_name,
                        "type": "local",
                        "tools": [t.get("name") for t in tools],
                        "tool_count": len(tools),
                        "status": "connected" if active and tools else "no_tools" if active else "error",
                        "path": server_info.get("path"),
                        "manifest": manifest,
                    }
                    if active and tools:
                        logger.info(
                            f"Connected to local MCP server: {server_name} with {len(tools)} tools"
                        )
                        self._push_env_mcp_connect(server_name, len(tools))
                        await self._auto_grant_mcp_tools(server_name, tools)
                else:
                    logger.warning(
                        f"Local MCP server {server_name} has no command in manifest"
                    )
                    discovered[server_name]["status"] = "invalid"

        # Connect to configured stdio servers using MCP protocol
        for server_name, server_config in list(self.mcp_servers.items()):
            if getattr(self, "_cancel_requested", False) or generation != getattr(self, "_connection_generation", 0):
                logger.info(
                    "MCP discovery cancelled while connecting configured servers"
                )
                break
            if self.mcp_servers.get(server_name) != server_config:
                continue
            effective = {**server_config, **getattr(self, "session_servers", {}).get(server_name, {})}
            if not effective.get("enabled", True):
                logger.debug(f"Skipping disabled MCP server: {server_name}")
                continue
            server_config = effective
            self.mcp_servers[server_name] = effective

            self.start_errors[server_name] = self._settings_error(server_config)
            if self.start_errors[server_name]:
                continue

            if server_config.get("type") in ("stdio", "http"):
                command = (
                    server_config.get("url") if server_config.get("type") == "http"
                    else self._command_from_config(server_config)
                )
                if command:
                    async with self._server_connection_lock(server_name):
                        if generation != getattr(self, "_connection_generation", 0):
                            break
                        existing = self.server_connections.get(server_name)
                        already_connected = bool(existing and existing.initialized)
                        if already_connected:
                            tools = [
                                {"name": name} for name, item in self.tool_registry.items()
                                if item.get("server") == server_name
                            ]
                        else:
                            tools = await self._connect_and_list_tools_unlocked(server_name, command)
                    if self._cancel_requested:
                        self.start_errors[server_name] = _CANCELLED
                    connection = self.server_connections.get(server_name)
                    active = bool(connection and connection.initialized)
                    discovered[server_name] = {
                        "name": server_name,
                        "type": server_config.get("type"),
                        "tools": [t.get("name") for t in tools],
                        "tool_count": len(tools),
                        "status": "connected" if active and tools else "no_tools" if active else "error",
                    }
                    if active and tools and not already_connected:
                        self._push_env_mcp_connect(server_name, len(tools))
                        await self._auto_grant_mcp_tools(server_name, tools)

        # Emit discovery completed event
        if self.event_bus:
            await self.event_bus.emit_with_hooks(
                EventType.MCP_SERVER_DISCOVERED,
                {"discovered_count": len(discovered), "servers": discovered},
                source="mcp_integration",
            )

        return discovered

    def _mcp_reload_lock(self) -> asyncio.Lock:
        lock = getattr(self, "_reload_lock", None)
        if lock is None:
            lock = self._reload_lock = asyncio.Lock()
        return lock

    async def reload_mcp_servers(self) -> Dict[str, Any]:
        async with self._mcp_reload_lock():
            return await self._reload_mcp_servers_unlocked()

    async def _reload_mcp_servers_unlocked(self) -> Dict[str, Any]:
        """Reload MCP configuration and reconnect enabled servers.

        This is the explicit hot-reload path used by `/mcp reload`. It
        closes active connections, clears stale in-memory configuration,
        reloads local/global config files, then runs normal discovery.

        Returns:
            Summary counts for configured, discovered, and reconnected
            servers after the reload.
        """
        self._cancel_requested = False

        if not self._mcp_enabled():
            await self.shutdown()
            await self._refresh_native_tools_after_reload()
            return {
                "configured": len(self.mcp_servers),
                "discovered": 0,
                "reconnected": 0,
                "failed": 0,
                "failed_servers": [],
                "cancelled": False,
            }

        await self.shutdown()
        self.start_errors = {}
        self.mcp_servers.clear()
        self._load_mcp_config()
        self.apply_session_servers()
        try:
            discovered = await self.discover_mcp_servers()
        finally:
            # Discovery replaces the MCP registry. Refresh the native API
            # snapshot after every reload, including partial/failed reloads,
            # so removed or newly discovered tools cannot remain stale in the
            # next LLM request.
            await self._refresh_native_tools_after_reload()

        configured_enabled = {
            name
            for name, config in self.mcp_servers.items()
            if config.get("enabled", True)
        }
        reconnected = {
            name
            for name in configured_enabled
            if (
                connection := self.server_connections.get(name)
            ) is not None
            and connection.initialized
        }
        failed_servers = sorted(configured_enabled - reconnected)
        cancelled = self._cancel_requested
        self._cancel_requested = False

        return {
            "configured": len(self.mcp_servers),
            "discovered": len(discovered) if isinstance(discovered, dict) else 0,
            "reconnected": len(reconnected),
            "failed": len(failed_servers),
            "failed_servers": failed_servers,
            # Without an error of its own it connected and stopped since, for example while the next one started.
            "failed_reasons": {
                name: self.start_errors.get(name) or (_CANCELLED if cancelled else _STOPPED)
                for name in failed_servers
            },
            "cancelled": cancelled,
        }

    def _server_connection_lock(self, server_name: str) -> asyncio.Lock:
        locks = getattr(self, "_server_connection_locks", None)
        if locks is None:
            locks = self._server_connection_locks = {}
        return locks.setdefault(server_name, asyncio.Lock())

    async def connect_mcp_server(self, server_name: str) -> None:
        """Connect only this server, leaving other server connections alone."""
        if not self._mcp_enabled():
            self.start_errors[server_name] = (
                "MCP is switched off for this agent. Its switch is in Settings > Plugins > MCP."
            )
            return
        async with self._mcp_reload_lock():
            override = self.session_servers.get(server_name)
            if isinstance(override, dict) and override.get("enabled") is False:
                self.session_servers[server_name] = {**override, "enabled": True}
            await self._connect_mcp_server_without_reload(server_name)

    async def _connect_mcp_server_without_reload(self, server_name: str) -> None:
        async with self._server_connection_lock(server_name):
            saved = self.configured_server(server_name)
            base = saved if saved is not None else self.mcp_servers.get(server_name) or {}
            config = {**base,
                      **self.session_servers.get(server_name, {})}
            if not isinstance(config, dict) or not config.get("enabled", True):
                raise ValueError(f"MCP server {server_name!r} is not enabled")
            connection = self.server_connections.get(server_name)
            if connection and connection.initialized:
                return
            self.mcp_servers[server_name] = config
            self.start_errors[server_name] = self._settings_error(config)
            if self.start_errors[server_name]:
                return
            command = config.get("url") if config.get("type") == "http" else self._command_from_config(config)
            if not isinstance(command, str) or not command:
                raise ValueError(f"MCP server {server_name!r} has an invalid connection")
            tools = await self._connect_and_list_tools_unlocked(server_name, command)
            if self.server_connections.get(server_name):
                await self._finish_connected_server(server_name, tools)

    async def _finish_connected_server(self, server_name: str, tools: List[Dict[str, Any]]) -> None:
        if tools:
            self._push_env_mcp_connect(server_name, len(tools))
            await self._auto_grant_mcp_tools(server_name, tools)
        await self._refresh_native_tools_after_reload()

    async def _finish_authorized_server(
        self, server_name: str, tools: List[Dict[str, Any]], expected_connection: Any = None,
    ) -> None:
        # A disconnect or replacement may have happened during authorization.
        async with self._server_connection_lock(server_name):
            active = self.server_connections.get(server_name)
            if expected_connection is not None and active is not expected_connection:
                return
            if active and active.initialized:
                current = [
                    tool for tool in tools
                    if isinstance(tool, dict)
                    and self.tool_registry.get(tool.get("name"), {}).get("server") == server_name
                ]
                await self._finish_connected_server(server_name, current)

    async def disconnect_mcp_server(self, server_name: str) -> None:
        async with self._mcp_reload_lock():
            attempts = [
                attempt_id for attempt_id, attempt in getattr(self, "_oauth_attempts", {}).items()
                if attempt[0] == server_name
            ]
            for attempt_id in attempts:
                # The authorization task can own the server lock while it
                # waits for the browser; cancel it before waiting for that lock.
                await self.cancel_mcp_authorization(attempt_id)
            async with self._server_connection_lock(server_name):
                await self._disconnect_mcp_server_unlocked(server_name)
                if server_name in getattr(self, "_pending_mcp_cleanup", {}):
                    raise ValueError("MCP server did not stop")

    async def disconnect_mcp_identity(self, server_name: str, identity: str, scope: str, operation_id: str) -> str:
        """Stop only live work belonging to one credential identity and owner."""
        if (not isinstance(server_name, str) or not server_name or len(server_name) > 64
                or not isinstance(identity, str) or re.fullmatch(r"mcp-oauth-[0-9a-f]{64}", identity) is None
                or not isinstance(scope, str) or re.fullmatch(r"[0-9]{1,32}:[0-9]{1,32}", scope) is None
                or not isinstance(operation_id, str) or re.fullmatch(r"[0-9a-f]{64}", operation_id) is None):
            raise ValueError("MCP connection identity is unavailable")
        async with self._mcp_reload_lock():
            attempts = [(attempt_id, attempt) for attempt_id, attempt in self._oauth_attempts.items()
                        if attempt[0] == server_name]
            candidates = [connection for connection in (
                self.server_connections.get(server_name), self._pending_mcp_cleanup.get(server_name),
                *(getattr(attempt[2], "_kollab_mcp_connection", None) for _, attempt in attempts),
            ) if connection is not None]
            if attempts and any(getattr(attempt[2], "_kollab_mcp_connection", None) is None for _, attempt in attempts):
                raise ValueError("MCP server stop is unconfirmed")
            known = {id(connection) for connection in candidates}
            if any(getattr(connection, "server_name", None) == server_name and id(connection) not in known
                   for connection in self._active_connections):
                raise ValueError("MCP server stop is unconfirmed")
            if not candidates:
                return "unrelated"
            matches = []
            for connection in candidates:
                if isinstance(connection, MCPServerConnection):
                    matches.append(False)
                    continue
                url = getattr(connection, "url", None)
                if not isinstance(url, str) or not url:
                    raise ValueError("MCP connection identity is unavailable")
                matches.append(secrets.compare_digest(MCPTokenStorage._identity(server_name, url), identity))
            if not any(matches):
                return "unrelated"
            if not all(matches):
                raise ValueError("MCP server identity changed")

            root = get_config_directory() / "oauth"
            registry = MCPConnectionRegistry(root, server_name, candidates[0].url)
            await asyncio.to_thread(registry.ensure_ownership)
            info = await asyncio.to_thread(root.lstat)
            if not stat.S_ISDIR(info.st_mode) or not info.st_ino:
                raise ValueError("MCP credential ownership is unavailable")
            if not secrets.compare_digest(f"{info.st_dev}:{info.st_ino}", scope):
                return "unrelated"
            async with registry.stop_guard(operation_id):
                for attempt_id, _attempt in attempts:
                    await self.cancel_mcp_authorization(attempt_id)
                async with self._server_connection_lock(server_name):
                    await self._disconnect_mcp_server_unlocked(server_name, allow_missing=True)
                    if server_name in self._pending_mcp_cleanup:
                        raise ValueError("MCP server did not stop")
            return "stopped"

    async def _disconnect_mcp_server_unlocked(
        self, server_name: str, *, allow_missing: bool = False,
        expected_connection: Any = None, cleanup_guard: Callable[[], bool] | None = None,
    ) -> None:
        """Disconnect one server for this integration without changing config."""
        server_config = self.mcp_servers.get(server_name)
        if not isinstance(server_config, dict):
            if not allow_missing:
                raise ValueError(f"MCP server {server_name!r} is not configured")
            server_config = None

        guard_lock = self._mcp_mutations._lock if cleanup_guard is not None else nullcontext()
        with guard_lock:
            if cleanup_guard is not None and (
                not cleanup_guard() or self.server_connections.get(server_name) is not expected_connection
            ):
                raise ValueError("MCP server changed during attach")
            connection = self.server_connections.pop(server_name, None)
            if cleanup_guard is not None:
                # Retire only the old connection's tools before yielding.
                self.tool_registry = {
                    tool_name: tool for tool_name, tool in self.tool_registry.items()
                    if tool.get("server") != server_name
                }
        if connection is None:
            await self._reconcile_mcp_cleanup(server_name)
        if server_name not in getattr(self, "_pending_mcp_cleanup", {}):
            getattr(self, "server_errors", {}).pop(server_name, None)
        try:
            if connection is not None and self.event_bus:
                await self.event_bus.emit_with_hooks(
                    EventType.MCP_SERVER_DISCONNECT,
                    {"server_name": server_name, "name": server_name},
                    source="mcp_integration",
                )
        finally:
            try:
                if connection is not None:
                    await self._close_mcp_connection(server_name, connection)
            finally:
                if connection is not None:
                    self._active_connections.discard(connection)
                with guard_lock:
                    may_clean = cleanup_guard is None or (
                        cleanup_guard() and self.server_connections.get(server_name) is None
                    )
                    if may_clean:
                        if server_config is None:
                            self.session_servers.pop(server_name, None)
                        else:
                            self.session_servers[server_name] = {
                                **self.session_servers.get(server_name, {}), "enabled": False,
                            }
                        self._mark_oauth_disconnected(server_name)
                    elif server_name in self._servers_with_dynamic_grants:
                        # A later owner may have changed settings or connected.
                        # Do not revoke its scope here; block a future reconnect
                        # until the detached connection's grants are reconciled.
                        self._pending_mcp_revocations.add(server_name)
                if may_clean:
                    await self._revoke_mcp_session_grants(server_name)
                    if cleanup_guard is None:
                        self.tool_registry = {
                            tool_name: tool
                            for tool_name, tool in self.tool_registry.items()
                            if tool.get("server") != server_name
                        }
                await self._refresh_native_tools_after_reload()

    async def _handle_mcp_elicitation(self, server_name: str, connection: Any, params: Any) -> Any:
        if (self.server_connections.get(server_name) is not connection
                or not getattr(connection, "initialized", False)):
            return mcp_types.ElicitResult(action="cancel")
        owner = connection._elicitation_operation_owner()
        if owner is None:
            return mcp_types.ElicitResult(action="cancel")
        try:
            with connection._pause_interaction_timeouts(owner):
                return await self.elicitation_broker.request(server_name, connection, params, operation=owner)
        except ValueError:
            return mcp_types.ErrorData(
                code=mcp_types.INVALID_PARAMS, message="MCP interaction is unsupported or invalid"
            )

    def _remember_mcp_connection_lease(self, connection: Any, lease: MCPConnectionLease) -> None:
        leases = getattr(self, "_connection_leases", None)
        if leases is None:
            leases = self._connection_leases = {}
        leases[id(connection)] = (connection, lease)

    def _release_mcp_connection_lease(self, connection: Any) -> None:
        leases = getattr(self, "_connection_leases", {})
        entry = leases.get(id(connection))
        if entry is not None and entry[0] is connection:
            leases.pop(id(connection))
            entry[1].close()

    def _release_unused_mcp_connection_lease(self, connection: Any) -> None:
        if (connection not in getattr(self, "_active_connections", set())
                and connection not in getattr(self, "_pending_mcp_cleanup", {}).values()
                and connection not in getattr(self, "server_connections", {}).values()):
            self._release_mcp_connection_lease(connection)

    async def _close_mcp_connection(self, server_name: str, connection: Any) -> bool:
        """Retain a failed close so a retry cannot start a second process."""
        pending = getattr(self, "_pending_mcp_cleanup", None)
        if pending is None:
            pending = self._pending_mcp_cleanup = {}
        errors = getattr(self, "server_errors", None)
        if errors is None:
            errors = self.server_errors = {}
        broker = getattr(self, "elicitation_broker", None)
        if broker is not None:
            await broker.cancel_owner(connection)
        try:
            await connection.close()
        except asyncio.CancelledError:
            pending[server_name] = connection
            errors[server_name] = "server_stop_failed"
            raise
        except Exception:
            pending[server_name] = connection
            errors[server_name] = "server_stop_failed"
            logger.warning("MCP server did not stop")
            return False
        if pending.get(server_name) is connection:
            pending.pop(server_name, None)
        if errors.get(server_name) == "server_stop_failed":
            errors.pop(server_name, None)
        self._release_mcp_connection_lease(connection)
        return True

    async def _reconcile_mcp_cleanup(self, server_name: str) -> bool:
        connection = getattr(self, "_pending_mcp_cleanup", {}).get(server_name)
        return connection is None or await self._close_mcp_connection(server_name, connection)

    def _mark_oauth_disconnected(self, server_name: str | None = None) -> None:
        results = getattr(self, "_oauth_results", {})
        for attempt_id, (owner, status) in results.items():
            if status == "connected" and (server_name is None or owner == server_name):
                results[attempt_id] = (owner, "disconnected")

    async def _revoke_mcp_session_grants(self, server_name: str) -> bool:
        """Remember failures so a reconnect cannot revive stale session grants."""
        pending = getattr(self, "_pending_mcp_revocations", None)
        if pending is None:
            pending = self._pending_mcp_revocations = set()
        known = getattr(self, "_servers_with_dynamic_grants", set())
        must_revoke = server_name in pending or server_name in known
        if self.event_bus is None:
            if must_revoke:
                pending.add(server_name)
                return False
            return True
        try:
            service = self.event_bus.get_service("llm_service")
            revoke = getattr(service, "revoke_disconnected_mcp_grants", None)
            if not callable(revoke):
                if must_revoke:
                    pending.add(server_name)
                    logger.warning("Could not revoke disconnected MCP session grants")
                    return False
                return True
            await revoke(server_name)
        except Exception:
            logger.warning("Could not revoke disconnected MCP session grants")
            if must_revoke:
                pending.add(server_name)
                return False
            return True
        pending.discard(server_name)
        known.discard(server_name)
        return True

    def note_dynamic_mcp_grant(self, server_name: str) -> None:
        """Record that reconnect must reconcile this server's session grants."""
        known = getattr(self, "_servers_with_dynamic_grants", None)
        if known is None:
            known = self._servers_with_dynamic_grants = set()
        known.add(server_name)

    async def _refresh_native_tools_after_reload(self) -> None:
        """Refresh the native tool schema snapshot after MCP state changes.

        ``discover_mcp_servers`` updates ``tool_registry`` but native API
        requests consume the separate snapshot held by ``NativeToolsHandler``.
        The LLM service is registered on the event bus after construction, so
        resolving it here keeps all reload callers (tool, slash command, and
        state service) on the same refresh path without coupling MCP to the
        concrete handler class.
        """
        if self.event_bus is None or not hasattr(self.event_bus, "get_service"):
            return

        try:
            llm_service = self.event_bus.get_service("llm_service")
        except Exception as exc:
            logger.debug("Unable to resolve LLM service after MCP reload: %s", exc)
            return
        if llm_service is None:
            return

        refresh = getattr(llm_service, "_load_native_tools", None)
        if not callable(refresh):
            native_tools = getattr(llm_service, "_native_tools", None)
            refresh = getattr(native_tools, "load_tools", None)
        if not callable(refresh):
            return

        try:
            await refresh()
            logger.info("Refreshed native tool schemas after MCP reload")
        except Exception as exc:
            # MCP connectivity remains useful even if the optional native
            # schema refresh fails; the next request can retry loading it.
            logger.warning("Failed to refresh native tools after MCP reload: %s", exc)

    async def cancel_active_connections(self) -> None:
        """Stop in-flight MCP work so an ESC request returns promptly.

        Only a server still starting or waiting on a request is closed; an
        idle one keeps running, since a cancelled turn that never called it
        has nothing to stop there.
        """
        self._cancel_requested = True
        self._connection_generation = getattr(self, "_connection_generation", 0) + 1
        getattr(self, "_pending_tool_aliases", {}).clear()

        connections: list[MCPServerConnection | MCPHttpConnection] = []
        for connection in [
            *self.server_connections.values(),
            *getattr(self, "_active_connections", set()),
        ]:
            busy = connection._pending_requests or not connection.initialized
            if busy and not any(existing is connection for existing in connections):
                connections.append(connection)

        if connections:
            await asyncio.gather(
                *(connection.close() for connection in connections),
                return_exceptions=True,
            )

    def _push_env_mcp_connect(self, server_name: str, tool_count: int) -> None:
        """Push a capability env event for MCP server connection.

        The connect flow must not fail because the env rail is down, but
        the outage must be visible.
        """
        try:
            from kollabor_ai.notifications.producer import push_env

            delivered = push_env(
                self.event_bus,
                "capability",
                f"+mcp:{server_name} ({tool_count} tools)",
                kind="mcp_connect",
                collapse_key=f"mcp:{server_name}",
            )
        except Exception:  # import or unexpected failure
            delivered = False
        if not delivered:
            logger.warning("MCP connection notification was NOT delivered")

    async def _auto_grant_mcp_tools(
        self,
        server_name: str,
        tools: List[Dict[str, Any]],
    ) -> None:
        """Fire inject_tool_grant for each tool when conditions are met.

        Skips when:
          - event_bus is missing (isolated test setup)
          - llm_service is not registered yet (early boot)
          - _first_turn_complete is False (boot-time connect — tools are
            already in the initial system prompt; per-tool grants would
            be noise)
          - config key plugins.mcp.auto_grant_mcp_tools is false

        Each grant updates bundle scope + injects a [notification]
        system message + pushes a +tool:<name> env-queue event via the
        producer wired in kollab-8os.
        """
        if self.event_bus is None:
            return
        try:
            llm_service = self.event_bus.get_service("llm_service")
        except Exception:
            return
        if llm_service is None:
            return

        if not getattr(llm_service, "_first_turn_complete", False):
            return

        config = getattr(llm_service, "config", None)
        if config is not None:
            try:
                enabled = config.get("plugins.mcp.auto_grant_mcp_tools", True)
            except Exception:
                enabled = True
            if not enabled:
                return

        bulk = getattr(llm_service, "inject_mcp_tool_grants", None)
        if callable(bulk):
            try:
                await bulk(server_name, [tool.get("name") for tool in tools if tool.get("name")])
            except Exception:
                logger.warning("Could not grant MCP session tools")
            return

        reason = f"mcp server {server_name} connected"
        for tool in tools:
            name = tool.get("name")
            if not name:
                continue
            try:
                await llm_service.inject_tool_grant(name, reason=reason)
            except Exception:
                logger.debug("Could not grant an MCP session tool")

    async def begin_local_mcp_authorization(self, server_name: str) -> Dict[str, Any]:
        """Start browser authorization when the client and daemon share a host."""
        attempt_id = ""

        async def callback(code: str | None, state: str, issuer: str | None, denial: str | None) -> None:
            try:
                if denial:
                    await self.cancel_mcp_authorization(attempt_id)
                    self._oauth_results[attempt_id] = (server_name, "denied")
                else:
                    await self.complete_mcp_authorization(attempt_id, code or "", state, issuer)
                    self._oauth_results[attempt_id] = (server_name, "connected")
            except MCPConnectionOwnershipChanged:
                self._oauth_results[attempt_id] = (server_name, "connection_guard_changed")
            except Exception:
                if self._oauth_results.get(attempt_id, (None, None))[1] != "connection_guard_changed":
                    self._oauth_results[attempt_id] = (server_name, "failed")

        receiver = MCPLoopbackCallback(callback)
        redirect_uri = await receiver.start()
        try:
            result = await self.begin_mcp_authorization(server_name, redirect_uri)
            if result.get("status") != "authorization_required":
                await receiver.close()
                return result
            attempt_id = result["attempt_id"]
            state = parse_qs(urlsplit(result["authorization_url"]).query).get("state", [])
            if len(state) != 1 or not state[0].isascii():
                await self.cancel_mcp_authorization(attempt_id)
                raise ValueError("MCP authorization challenge is invalid")
            attempt = self._oauth_attempts.get(attempt_id)
            if attempt is None or attempt[0] != server_name:
                raise ValueError("MCP authorization expired or was cancelled")
            receiver.expect_state(state[0])
            receiver.expect_issuer(attempt[1].validate_response_issuer)
            self._oauth_callbacks[attempt_id] = receiver
            return result
        except BaseException:
            await receiver.close()
            raise

    async def begin_remote_mcp_authorization(
        self, server_name: str, callback_uri: str, *, _attempt_id: str | None = None,
        _endpoint_identity: str | None = None, _recovery_scope: str | None = None,
    ) -> Dict[str, Any]:
        """Start an internal remote flow using a validated local operator callback."""
        callback_uri = validate_remote_callback_uri(callback_uri)
        if _attempt_id is None:
            result = await self.begin_mcp_authorization(server_name, callback_uri)
        else:
            result = await self.begin_mcp_authorization(
                server_name, callback_uri, _attempt_id=_attempt_id, _endpoint_identity=_endpoint_identity,
                _recovery_scope=_recovery_scope,
            )
        if result.get("status") == "authorization_required":
            attempt_id = result.get("attempt_id")
            attempt = self._oauth_attempts.get(attempt_id) if isinstance(attempt_id, str) else None
            if attempt is None or attempt[0] != server_name:
                raise ValueError("MCP authorization expired or was cancelled")
            try:
                challenge_url = result.get("authorization_url")
                if not isinstance(challenge_url, str):
                    raise ValueError
                attempt[1].validate_remote_challenge(callback_uri, challenge_url)
            except Exception:
                try:
                    await self.cancel_mcp_authorization(attempt_id)
                except Exception:
                    logger.warning("Could not cancel an invalid MCP authorization challenge")
                raise ValueError("MCP authorization challenge is invalid") from None
            remote_attempts = getattr(self, "_remote_oauth_attempts", None)
            if remote_attempts is None:
                remote_attempts = self._remote_oauth_attempts = set()
            remote_attempts.add(attempt_id)
            return {**result, "callback_uri": callback_uri}
        if result.get("status") == "connected":
            return {**result, "callback_uri": callback_uri}
        return result

    @staticmethod
    def _valid_remote_operation(server_name: str, operation_id: str) -> bool:
        return (isinstance(server_name, str) and 0 < len(server_name) <= 64
                and isinstance(operation_id, str)
                and re.fullmatch(r"[A-Za-z0-9_-]{20,128}", operation_id) is not None)

    def fenced_mcp_server_identity(self, server_name: str) -> str:
        config = self.mcp_servers.get(server_name)
        if (not isinstance(config, dict) or config.get("type") != "http"
                or not isinstance(config.get("url"), str) or self._validate_server_config(server_name, config)):
            raise ValueError("MCP server identity is unavailable")
        return _mcp_recovery_endpoint_identity(config["url"])

    def fenced_mcp_recovery_scope(self) -> str:
        """Identify the journal that belongs to this agent's config root."""
        directory = get_config_directory() / "engine" / "mcp-authorization"
        try:
            if not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "O_DIRECTORY"):
                raise ValueError
            private_fs.check_private_dir(directory.parent)
            private_fs.check_private_dir(directory)
            fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                opened = os.fstat(fd)
                current = os.lstat(directory)
                if (not stat.S_ISDIR(opened.st_mode) or not private_fs.owned_private(directory, opened)
                        or (opened.st_dev, opened.st_ino) != (current.st_dev, current.st_ino)):
                    raise ValueError
                return f"{opened.st_dev}:{opened.st_ino}"
            finally:
                os.close(fd)
        except (OSError, ValueError):
            raise ValueError("MCP recovery storage is unavailable") from None

    async def begin_fenced_remote_mcp_authorization(
        self, server_name: str, callback_uri: str, operation_id: str, endpoint_identity: str, recovery_scope: str,
    ) -> Dict[str, Any]:
        """Start once using the caller's already-persisted operation identifier."""
        if (not self._valid_remote_operation(server_name, operation_id)
                or not isinstance(endpoint_identity, str) or re.fullmatch(r"[a-f0-9]{64}", endpoint_identity) is None
                or not secrets.compare_digest(self.fenced_mcp_server_identity(server_name), endpoint_identity)):
            raise ValueError("Invalid remote MCP authorization operation")
        if recovery_scope != self.fenced_mcp_recovery_scope():
            raise ValueError("MCP recovery storage does not match the agent")
        with _REMOTE_AUTH_FENCES_LOCK:
            if operation_id in _REMOTE_AUTH_FENCES:
                raise ValueError("Remote MCP authorization operation already exists")
            if len(_REMOTE_AUTH_FENCES) >= 128:
                raise ValueError("Remote MCP authorization capacity reached; restart the agent")
            fence = _RemoteAuthorizationFence(
                server_name, weakref.ref(self), asyncio.get_running_loop(), endpoint_identity=endpoint_identity,
            )
            task = asyncio.create_task(
                self.begin_remote_mcp_authorization(
                    server_name, callback_uri, _attempt_id=operation_id, _endpoint_identity=endpoint_identity,
                    _recovery_scope=recovery_scope,
                )
            )
            fence.task = task
            _REMOTE_AUTH_FENCES[operation_id] = fence

        def consume_result(done: asyncio.Task) -> None:
            with _REMOTE_AUTH_FENCES_LOCK:
                if fence.task is done:
                    fence.task = None
            if not done.cancelled():
                done.exception()

        task.add_done_callback(consume_result)
        return await asyncio.shield(task)

    async def abandon_fenced_remote_mcp_authorization(self, server_name: str | None, operation_id: str) -> None:
        """Fence late starts and confirm cleanup without requiring a saved server name."""
        if not self._valid_remote_operation(server_name if server_name is not None else "_", operation_id):
            raise ValueError("Invalid remote MCP authorization operation")
        with _REMOTE_AUTH_FENCES_LOCK:
            fence = _REMOTE_AUTH_FENCES.get(operation_id)
            if fence is None:
                if len(_REMOTE_AUTH_FENCES) >= 128:
                    raise ValueError("Remote MCP authorization capacity reached; restart the agent")
                fence = _RemoteAuthorizationFence(server_name, weakref.ref(self), asyncio.get_running_loop())
                _REMOTE_AUTH_FENCES[operation_id] = fence
            elif ((server_name is not None and fence.server != server_name) or fence.owner() is not self
                    or fence.loop is not asyncio.get_running_loop()):
                raise ValueError("Remote MCP authorization owner changed; cleanup is incomplete")
            fence.abandoned = True
        async with fence.cleanup_lock:
            task = fence.task
            if task is not None and not task.done():
                if not task.cancelling():
                    task.cancel()
                try:
                    await asyncio.shield(task)
                except asyncio.CancelledError:
                    current = asyncio.current_task()
                    if current is not None and current.cancelling():
                        raise
                except Exception:
                    pass
            if fence.server is not None:
                await self.abandon_mcp_authorization_start(fence.server, operation_id)

    async def complete_fenced_remote_mcp_authorization(
        self, server_name: str, operation_id: str, endpoint_identity: str,
        state: str, issuer: str | None, code: str | None, error: str | None,
    ) -> Dict[str, Any]:
        """Complete only the original operation while excluding concurrent cleanup."""
        if (not self._valid_remote_operation(server_name, operation_id)
                or not isinstance(endpoint_identity, str) or re.fullmatch(r"[a-f0-9]{64}", endpoint_identity) is None):
            raise ValueError("Invalid remote MCP authorization operation")
        with _REMOTE_AUTH_FENCES_LOCK:
            fence = _REMOTE_AUTH_FENCES.get(operation_id)
            if (fence is None or fence.server != server_name or fence.owner() is not self
                    or fence.loop is not asyncio.get_running_loop() or fence.endpoint_identity != endpoint_identity
                    or fence.abandoned):
                raise ValueError("Invalid remote MCP authorization operation")
        async with fence.cleanup_lock:
            with _REMOTE_AUTH_FENCES_LOCK:
                if fence.abandoned:
                    raise ValueError("Invalid remote MCP authorization operation")
            if not secrets.compare_digest(self.fenced_mcp_server_identity(server_name), endpoint_identity):
                raise ValueError("MCP server identity changed")
            return await self.complete_remote_mcp_authorization(server_name, operation_id, state, issuer, code, error)

    async def complete_remote_mcp_authorization(
        self, server_name: str, attempt_id: str, state: str, issuer: str | None,
        code: str | None, error: str | None,
    ) -> Dict[str, Any]:
        """Consume an internally delivered callback after state and issuer validation.

        The engine must bind this call to the initiating authenticated device.
        """
        attempt = self._oauth_attempts.get(attempt_id) if isinstance(attempt_id, str) else None
        if (attempt is None or attempt[0] != server_name
                or attempt_id not in getattr(self, "_remote_oauth_attempts", set())):
            raise ValueError("Invalid or expired OAuth callback")
        if (code is None) == (error is None):
            raise InvalidRemoteMCPCallback("Invalid or expired OAuth callback")
        value = code if code is not None else error
        if (not isinstance(value, str) or not value or len(value) > (8192 if code is not None else 256)
                or any(not 32 <= ord(char) <= 126 for char in value)
                or (issuer is not None and (not isinstance(issuer, str) or not issuer or len(issuer) > 8192))):
            raise InvalidRemoteMCPCallback("Invalid or expired OAuth callback")
        try:
            attempt[1].validate_remote_response(state, issuer)
        except ValueError:
            raise InvalidRemoteMCPCallback("Invalid or expired OAuth callback") from None
        self._remote_oauth_attempts.discard(attempt_id)
        try:
            if error is not None:
                await self.cancel_mcp_authorization(attempt_id)
                self._oauth_results[attempt_id] = (server_name, "denied")
                return {"status": "denied"}
            if code is None:
                raise ValueError("Invalid or expired OAuth callback")
            return await self.complete_mcp_authorization(attempt_id, code, state, issuer)
        except (Exception, asyncio.CancelledError):
            async def cleanup() -> None:
                async with asyncio.timeout(65):
                    await self.abandon_mcp_authorization_start(server_name, attempt_id)

            cleanup_task = asyncio.create_task(cleanup())
            while not cleanup_task.done():
                try:
                    await asyncio.shield(cleanup_task)
                except asyncio.CancelledError:
                    continue
                except Exception:
                    break
            try:
                cleanup_task.result()
            except (Exception, asyncio.CancelledError):
                logger.warning("Could not clean up a failed remote MCP authorization")
            raise

    def mcp_authorization_status(self, server_name: str, attempt_id: str) -> str:
        attempt = self._oauth_attempts.get(attempt_id)
        if attempt and attempt[0] == server_name:
            return "pending"
        result = self._oauth_results.get(attempt_id)
        return result[1] if result and result[0] == server_name else "expired"

    async def _mcp_authorization_inputs(
        self, server_name: str, url: str, config: Dict[str, Any],
    ) -> tuple[MCPTokenStorage, Dict[str, Any]]:
        metadata_url = config.get("client_metadata_url")
        options: Dict[str, Any] = {"client_metadata_url": metadata_url} if metadata_url else {}
        reference = config.get("client_registration_ref")
        if ("client_registration_ref" in config
                and (not isinstance(reference, str) or not reference or len(reference) > 256)):
            raise ValueError("MCP client registration is unavailable")
        if reference:
            options["registration_key"] = reference
        storage = MCPTokenStorage(server_name, url, **options)
        if reference:
            try:
                async with storage.lease():
                    options["client_registration"] = await storage.get_registration(reference)
            except Exception:
                raise ValueError("MCP client registration is unavailable") from None
        return storage, options

    async def begin_mcp_authorization(
        self, server_name: str, redirect_uri: str, *, _attempt_id: str | None = None,
        _endpoint_identity: str | None = None, _recovery_scope: str | None = None,
    ) -> Dict[str, Any]:
        """Start one authorization attempt; caller must bind the redirect to its device."""
        config = self.mcp_servers.get(server_name)
        if not isinstance(config, dict) or config.get("type") != "http":
            raise ValueError("Remote MCP server is not configured")
        config = dict(config)
        url = config.get("url")
        if not isinstance(url, str) or self._validate_server_config(server_name, config):
            raise ValueError("Remote MCP server URL is invalid")
        if (_endpoint_identity is not None
                and not secrets.compare_digest(_mcp_recovery_endpoint_identity(url), _endpoint_identity)):
            raise ValueError("MCP server identity changed")
        if _recovery_scope is not None and _recovery_scope != self.fenced_mcp_recovery_scope():
            raise ValueError("MCP recovery storage does not match the agent")
        if _attempt_id is not None and _attempt_id in self._oauth_attempts:
            raise ValueError("MCP authorization operation already exists")
        if any(attempt[0] == server_name for attempt in self._oauth_attempts.values()):
            raise ValueError("Authorization is already in progress for this server")

        try:
            lease = await MCPConnectionRegistry(get_config_directory() / "oauth", server_name, url).acquire()
        except MCPConnectionOwnershipChanged:
            self.server_errors[server_name] = "connection_guard_changed"
            self.start_errors[server_name] = MCP_OWNERSHIP_CHANGED_MESSAGE
            raise
        if self.server_errors.get(server_name) == "connection_guard_changed":
            self.server_errors.pop(server_name, None)
            if self.start_errors.get(server_name) == MCP_OWNERSHIP_CHANGED_MESSAGE:
                self.start_errors.pop(server_name, None)
        try:
            storage, auth_options = await self._mcp_authorization_inputs(server_name, url, config)
            authorization = MCPAuthorization(url, redirect_uri, storage, **auth_options)
            connection = MCPHttpConnection(server_name, url, auth=authorization.provider, startup_timeout=300)
            self._remember_mcp_connection_lease(connection, lease)
        except BaseException:
            lease.close()
            raise
        attempt_id = _attempt_id if _attempt_id is not None else secrets.token_urlsafe(24)
        connection._mcp_authorization_attempt_id = attempt_id
        connect_started = False

        async def connect_authorized() -> List[Dict[str, Any]]:
            nonlocal connect_started
            connect_started = True
            try:
                tools = await self._connect_and_list_tools(server_name, url, connection_override=connection)
                if getattr(connection, "error_kind", None) == "connection_guard_changed":
                    raise MCPConnectionOwnershipChanged("MCP credential ownership changed")
                await self._finish_authorized_server(server_name, tools, connection)
                current = asyncio.current_task()
                if current is not None:
                    setattr(current, "_kollab_mcp_finalized", True)
                return tools
            finally:
                self._release_unused_mcp_connection_lease(connection)

        task = asyncio.create_task(
            connect_authorized(),
            name=f"mcp_oauth:{server_name}",
        )
        setattr(task, "_kollab_mcp_connection", connection)
        self._oauth_attempts[attempt_id] = (server_name, authorization, task)

        def finished(done: asyncio.Task) -> None:
            if not connect_started:
                self._release_mcp_connection_lease(connection)
            self._oauth_attempts.pop(attempt_id, None)
            getattr(self, "_remote_oauth_attempts", set()).discard(attempt_id)
            receiver = self._oauth_callbacks.pop(attempt_id, None)
            if receiver is not None:
                asyncio.create_task(receiver.close())
            active = self.server_connections.get(server_name)
            if getattr(connection, "error_kind", None) == "connection_guard_changed":
                status = "connection_guard_changed"
            else:
                status = "connected" if active is connection and active.initialized else "failed"
            self._oauth_results.setdefault(attempt_id, (server_name, status))
            while len(self._oauth_results) > 256:
                self._oauth_results.pop(next(iter(self._oauth_results)))
            if not done.cancelled():
                done.exception()

        task.add_done_callback(finished)
        challenge = asyncio.create_task(authorization.challenge())
        try:
            done, _ = await asyncio.wait((task, challenge), return_when=asyncio.FIRST_COMPLETED)
            if task in done:
                await task
                active = self.server_connections.get(server_name)
                if active is connection and active.initialized:
                    return {"status": "connected", "attempt_id": attempt_id}
                raise ValueError("MCP authorization could not start")
            return {"status": "authorization_required", "attempt_id": attempt_id, "authorization_url": await challenge}
        except BaseException:
            authorization.cancel()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            raise
        finally:
            if not challenge.done():
                challenge.cancel()
                await asyncio.gather(challenge, return_exceptions=True)

    async def complete_mcp_authorization(
        self, attempt_id: str, code: str, state: str, issuer: str | None = None,
    ) -> Dict[str, Any]:
        attempt = self._oauth_attempts.get(attempt_id)
        if attempt is None:
            raise ValueError("MCP authorization expired or was cancelled")
        server_name, authorization, task = attempt
        authorization.complete(code=code, state=state, issuer=issuer)
        try:
            tools = await asyncio.wait_for(asyncio.shield(task), timeout=60)
        except TimeoutError:
            authorization.cancel()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            raise ValueError("MCP authorization timed out") from None
        if not getattr(task, "_kollab_mcp_finalized", False):
            expected = getattr(task, "_kollab_mcp_connection", None)
            if expected is None:
                await self._finish_authorized_server(server_name, tools)
            else:
                await self._finish_authorized_server(server_name, tools, expected)
        active = self.server_connections.get(server_name)
        expected = getattr(task, "_kollab_mcp_connection", None)
        if not active or not active.initialized or (expected is not None and active is not expected):
            raise ValueError("MCP authorization failed")
        return {"status": "connected", "server_name": server_name}

    async def cancel_mcp_authorization(self, attempt_id: str) -> None:
        getattr(self, "_remote_oauth_attempts", set()).discard(attempt_id)
        attempt = self._oauth_attempts.get(attempt_id)
        if attempt is None:
            return
        _, authorization, task = attempt
        self._oauth_results[attempt_id] = (attempt[0], "cancelled")
        receiver = self._oauth_callbacks.pop(attempt_id, None)
        if receiver is not None:
            await receiver.close()
        authorization.cancel()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        self._oauth_attempts.pop(attempt_id, None)

    async def abandon_mcp_authorization_start(self, server_name: str, attempt_id: str) -> None:
        """Discard a start whose caller went away, without closing a replacement."""
        if not isinstance(attempt_id, str) or not attempt_id:
            return
        attempt = self._oauth_attempts.get(attempt_id)
        if attempt is not None and attempt[0] == server_name:
            await self.cancel_mcp_authorization(attempt_id)
        async with self._mcp_reload_lock():
            async with self._server_connection_lock(server_name):
                active = self.server_connections.get(server_name)
                closed_active = False
                if getattr(active, "_mcp_authorization_attempt_id", None) == attempt_id:
                    await self._disconnect_mcp_server_unlocked(server_name, allow_missing=True)
                    closed_active = True
                pending = getattr(self, "_pending_mcp_cleanup", {}).get(server_name)
                if getattr(pending, "_mcp_authorization_attempt_id", None) == attempt_id:
                    if closed_active or not await self._reconcile_mcp_cleanup(server_name):
                        raise ValueError("MCP authorization cleanup failed")

    async def _connect_and_list_tools(
        self, server_name: str, command: str,
        connection_override: MCPHttpConnection | None = None,
        expected_generation: int | None = None,
    ) -> List[Dict[str, Any]]:
        async with self._server_connection_lock(server_name):
            if expected_generation is not None and expected_generation != getattr(self, "_connection_generation", 0):
                return []
            return await self._connect_and_list_tools_unlocked(server_name, command, connection_override)

    async def _connect_and_list_tools_unlocked(
        self, server_name: str, command: str,
        connection_override: MCPHttpConnection | None = None,
    ) -> List[Dict[str, Any]]:
        config = self.mcp_servers.get(server_name, {})
        lease = None
        if isinstance(config, dict) and config.get("type") == "http" and connection_override is None:
            try:
                lease = await MCPConnectionRegistry(get_config_directory() / "oauth", server_name, command).acquire()
            except (MCPConnectionBusy, OSError, RuntimeError) as exc:
                busy = isinstance(exc, MCPConnectionBusy)
                changed = isinstance(exc, MCPConnectionOwnershipChanged)
                self.server_errors[server_name] = (
                    "connection_guard_changed" if changed else "connection_guard_busy" if busy
                    else "connection_guard_unavailable"
                )
                self.start_errors[server_name] = (
                    MCP_OWNERSHIP_CHANGED_MESSAGE if changed else "Another MCP setup is in progress. Try again." if busy
                    else "Kollab could not access local connection storage. Check permissions and try again."
                )
                return []
        try:
            return await self._connect_and_list_tools_with_lease(server_name, command, connection_override, lease)
        finally:
            if lease is not None:
                entries = getattr(self, "_connection_leases", {})
                owner = next((item[0] for item in entries.values() if item[1] is lease), None)
                if owner is None:
                    lease.close()
                else:
                    self._release_unused_mcp_connection_lease(owner)

    async def _connect_and_list_tools_with_lease(
        self, server_name: str, command: str, connection_override: MCPHttpConnection | None,
        lease: MCPConnectionLease | None,
    ) -> List[Dict[str, Any]]:
        """Connect to an MCP server and list its tools.

        Start the configured transport, negotiate its protocol, and register
        the discovered tools.

        Args:
            server_name: Name of the server
            command: Command to start the server

        Returns:
            List of tool definitions from the server
        """
        if not _safe_mcp_name(server_name):
            raise ValueError("Invalid MCP server name")
        generation = getattr(self, "_connection_generation", 0)
        server_config = self.mcp_servers.get(server_name, {})
        remote = server_config.get("type") == "http"
        errors = getattr(self, "server_errors", None)
        if errors is None:
            errors = self.server_errors = {}
        if not await self._reconcile_mcp_cleanup(server_name):
            return []
        errors.pop(server_name, None)
        self.start_errors.pop(server_name, None)
        if server_name in getattr(self, "_pending_mcp_revocations", set()):
            if not await self._revoke_mcp_session_grants(server_name):
                errors[server_name] = "scope_revoke_pending"
                return []
        # Emit server connection attempt event without leaking endpoint query data.
        if self.event_bus:
            await self.event_bus.emit_with_hooks(
                EventType.MCP_SERVER_CONNECT,
                {"server_name": server_name, "command": "remote HTTP" if remote else command},
                source="mcp_integration",
            )

        if generation != getattr(self, "_connection_generation", 0):
            return []

        # Close existing connection if any
        if server_name in self.server_connections:
            previous = self.server_connections.pop(server_name)
            self.tool_registry = {
                name: tool for name, tool in self.tool_registry.items()
                if tool.get("server") != server_name
            }
            if not await self._close_mcp_connection(server_name, previous):
                self._active_connections.discard(previous)
                await self._revoke_mcp_session_grants(server_name)
                await self._refresh_native_tools_after_reload()
                return []
            self._active_connections.discard(previous)
            if generation != getattr(self, "_connection_generation", 0):
                return []
        self.tool_registry = {
            name: tool for name, tool in self.tool_registry.items()
            if tool.get("server") != server_name
        }

        configured_env = server_config.get("env", {})
        if not isinstance(configured_env, dict):
            configured_env = {}

        # Preserve per-server runtime configuration (for example the web URL
        # and shared inbox key) while letting an explicit engine/session
        # credential take precedence over ambient or config values.
        extra_env = {
            str(key): str(value)
            for key, value in configured_env.items()
            if value is not None
        }

        # Create new connection, injecting session auth into subprocess env
        if remote and connection_override is not None:
            connection = connection_override
        elif remote and ("client_registration_ref" in server_config
                         or MCPTokenStorage.has_prior_attempt(server_name, command)):
            try:
                storage, auth_options = await self._mcp_authorization_inputs(server_name, command, server_config)
            except ValueError:
                errors[server_name] = "registration_unavailable"
                self.start_errors[server_name] = (
                    "The saved client registration is unavailable. Check credential storage."
                )
                return []
            authorization = MCPAuthorization(
                command, "http://127.0.0.1:1/callback", storage, interactive=False, **auth_options
            )
            connection = MCPHttpConnection(server_name, command, auth=authorization.provider)
        elif remote:
            connection = MCPHttpConnection(server_name, command)
        else:
            connection = MCPServerConnection(
                server_name, command, cwd=self.workspace, extra_env=extra_env
            )
        if lease is not None:
            self._remember_mcp_connection_lease(connection, lease)
        set_elicitation_callback = getattr(connection, "set_elicitation_callback", None)
        if callable(set_elicitation_callback):
            async def elicit(_context: Any, params: Any) -> Any:
                return await self._handle_mcp_elicitation(server_name, connection, params)
            set_elicitation_callback(elicit)
        set_change_handler = getattr(connection, "set_tools_changed_handler", None)
        if callable(set_change_handler):
            async def tools_changed() -> None:
                await self._refresh_changed_mcp_tools(server_name, command, connection)
            set_change_handler(tools_changed)
        set_paused_handler = getattr(connection, "set_tools_subscription_paused_handler", None)
        if callable(set_paused_handler):
            async def subscription_paused() -> bool:
                return await self._mcp_subscription_paused(server_name, connection)
            set_paused_handler(subscription_paused)
        set_lost_handler = getattr(connection, "set_tools_subscription_lost_handler", None)
        if callable(set_lost_handler):
            async def subscription_lost() -> None:
                await self._mcp_subscription_lost(server_name, connection)
            set_lost_handler(subscription_lost)
        self._active_connections.add(connection)

        async def superseded() -> bool:
            if generation == getattr(self, "_connection_generation", 0):
                return False
            await self._close_mcp_connection(server_name, connection)
            self._active_connections.discard(connection)
            return True

        # Fall back to the ambient env when the caller didn't pass an explicit
        # token/id. A mentiko chain-run agent is launched via application.py,
        # which constructs MCPIntegration WITHOUT user_token/session_id — but
        # the mentiko engine exports these into the agent's environment.
        # Without this fallback the MCP subprocess gets an empty token and
        # every ops call fails "session auth required". Explicit integration
        # values take precedence over both sources.
        if self.user_token or os.environ.get("MENTIKO_SESSION_TOKEN"):
            extra_env["MENTIKO_SESSION_TOKEN"] = self.user_token or os.environ[
                "MENTIKO_SESSION_TOKEN"
            ]
        if self.session_id or os.environ.get("MENTIKO_SESSION_ID"):
            extra_env["MENTIKO_SESSION_ID"] = self.session_id or os.environ[
                "MENTIKO_SESSION_ID"
            ]

        try:
            connected = await connection.connect()
        except asyncio.CancelledError:
            await self._close_mcp_connection(server_name, connection)
            self._active_connections.discard(connection)
            raise
        except Exception:
            errors[server_name] = "connection_failed"
            self.start_errors[server_name] = "Its program could not be started." if not remote else "Could not connect."
            await self._close_mcp_connection(server_name, connection)
            self._active_connections.discard(connection)
            logger.warning("MCP server connection failed")
            return []
        if await superseded():
            return []
        if not connected:
            errors[server_name] = getattr(connection, "error_kind", None) or "connection_failed"
            self.start_errors[server_name] = (
                MCP_OWNERSHIP_CHANGED_MESSAGE if errors[server_name] == "connection_guard_changed"
                else getattr(connection, "start_error", "") or "Could not connect."
            )
            await self._close_mcp_connection(server_name, connection)
            self._active_connections.discard(connection)
            logger.warning(f"Failed to connect to MCP server: {server_name}")
            if self.event_bus:
                await self.event_bus.emit_with_hooks(
                    EventType.MCP_SERVER_ERROR,
                    {
                        "server_name": server_name,
                        "error": "Failed to connect to remote server" if remote else "Failed to start server process",
                    },
                    source="mcp_integration",
                )
            return []

        try:
            initialized = await connection.initialize()
        except asyncio.CancelledError:
            await self._close_mcp_connection(server_name, connection)
            self._active_connections.discard(connection)
            raise
        except Exception:
            errors[server_name] = "connection_failed"
            self.start_errors[server_name] = "It could not finish starting."
            await self._close_mcp_connection(server_name, connection)
            self._active_connections.discard(connection)
            logger.warning("MCP server initialization failed")
            return []
        if await superseded():
            return []
        if not initialized:
            errors[server_name] = "connection_failed"
            self.start_errors[server_name] = getattr(connection, "start_error", "") or "It could not finish starting."
            logger.warning(f"Failed to initialize MCP server: {server_name}")
            await self._close_mcp_connection(server_name, connection)
            self._active_connections.discard(connection)
            if self.event_bus:
                await self.event_bus.emit_with_hooks(
                    EventType.MCP_SERVER_ERROR,
                    {"server_name": server_name, "error": "Initialization failed"},
                    source="mcp_integration",
                )
            return []

        if _tool_monitor_lost(connection):
            errors[server_name] = "change_notifications_unavailable"
            await self._close_mcp_connection(server_name, connection)
            self._active_connections.discard(connection)
            return []

        # List tools
        try:
            tools = await connection.list_tools()
        except asyncio.CancelledError:
            await self._close_mcp_connection(server_name, connection)
            self._active_connections.discard(connection)
            raise
        except Exception:
            errors[server_name] = "discovery_failed"
            self.start_errors[server_name] = "It started, but did not list its tools."
            logger.warning("MCP tool discovery failed for %s", server_name)
            await self._close_mcp_connection(server_name, connection)
            self._active_connections.discard(connection)
            if self.event_bus:
                await self.event_bus.emit_with_hooks(
                    EventType.MCP_SERVER_ERROR,
                    {"server_name": server_name, "error": self.start_errors[server_name]},
                    source="mcp_integration",
                )
            return []

        if await superseded():
            return []

        # list_tools owns request timeout cleanup. A timed-out or cancelled
        # connection has already been closed and must not be registered as
        # successfully reconnected just because it returned an empty list.
        if not connection.initialized:
            self.start_errors[server_name] = "It started, but did not list its tools."
            await self._close_mcp_connection(server_name, connection)
            self._active_connections.discard(connection)
            if self.event_bus:
                await self.event_bus.emit_with_hooks(
                    EventType.MCP_SERVER_ERROR,
                    {"server_name": server_name, "error": self.start_errors[server_name]},
                    source="mcp_integration",
                )
            return []

        return await self._publish_mcp_tools(server_name, command, connection, tools, generation, remote)

    async def _mcp_subscription_paused(self, server_name: str, connection: Any) -> bool:
        async with self._mcp_reload_lock():
            async with self._server_connection_lock(server_name):
                if self.server_connections.get(server_name) is not connection:
                    return False
                if not getattr(connection, "tool_notifications_required", True):
                    return True
                old_tools = {
                    name: record for name, record in self.tool_registry.items()
                    if record.get("server") == server_name
                }
                for record in old_tools.values():
                    record["enabled"] = False
                self.server_errors[server_name] = "change_notifications_recovering"
                await self._refresh_native_tools_after_reload()
                if not await self._revoke_mcp_session_grants(server_name):
                    self.server_errors[server_name] = "scope_revoke_pending"
                    return False
                self.tool_registry = {
                    name: record for name, record in self.tool_registry.items()
                    if record.get("server") != server_name
                }
                try:
                    for name in old_tools:
                        if self.event_bus:
                            await self.event_bus.emit_with_hooks(
                                EventType.MCP_TOOL_UNREGISTER,
                                {"server_name": server_name, "tool_name": name},
                                source="mcp_integration",
                            )
                except Exception:
                    logger.warning("Could not retire changed MCP tools")
                    return False
                await self._refresh_native_tools_after_reload()
                return True

    async def _mcp_subscription_lost(self, server_name: str, connection: Any) -> None:
        async with self._mcp_reload_lock():
            async with self._server_connection_lock(server_name):
                if self.server_connections.get(server_name) is not connection:
                    return
                if not getattr(connection, "tool_notifications_required", True):
                    return
                self.server_connections.pop(server_name, None)
                for record in self.tool_registry.values():
                    if record.get("server") == server_name:
                        record["enabled"] = False
                await self._revoke_mcp_session_grants(server_name)
                self.tool_registry = {
                    name: record for name, record in self.tool_registry.items()
                    if record.get("server") != server_name
                }
                self.server_errors[server_name] = "change_notifications_unavailable"
                await self._close_mcp_connection(server_name, connection)
                await self._refresh_native_tools_after_reload()
                if self.event_bus:
                    try:
                        await self.event_bus.emit_with_hooks(
                            EventType.MCP_SERVER_ERROR,
                            {"server_name": server_name, "error": "MCP tool change monitoring stopped"},
                            source="mcp_integration",
                        )
                    except Exception:
                        logger.warning("Could not publish an MCP connection error")

    async def _refresh_changed_mcp_tools(self, server_name: str, command: str, connection: Any) -> None:
        """Retire old tools, then republish discovery on the same connection."""
        async with self._mcp_reload_lock():
            async with self._server_connection_lock(server_name):
                if self.server_connections.get(server_name) is not connection or not connection.initialized:
                    return
                generation = getattr(self, "_connection_generation", 0)
                old_tools = {
                    name: record for name, record in self.tool_registry.items()
                    if record.get("server") == server_name
                }
                for record in old_tools.values():
                    record["enabled"] = False
                await self._refresh_native_tools_after_reload()
                if not await self._revoke_mcp_session_grants(server_name):
                    self.server_errors[server_name] = "scope_revoke_pending"
                    return
                self.server_errors.pop(server_name, None)
                self.tool_registry = {
                    name: record for name, record in self.tool_registry.items()
                    if record.get("server") != server_name
                }

                async def fail_refresh() -> None:
                    if self.server_connections.get(server_name) is connection:
                        self.server_connections.pop(server_name, None)
                    self.server_errors[server_name] = "tool_refresh_failed"
                    await self._close_mcp_connection(server_name, connection)
                    await self._refresh_native_tools_after_reload()
                    if self.event_bus:
                        try:
                            await self.event_bus.emit_with_hooks(
                                EventType.MCP_SERVER_ERROR,
                                {"server_name": server_name, "error": "MCP tool refresh failed"},
                                source="mcp_integration",
                            )
                        except Exception:
                            logger.warning("Could not publish an MCP connection error")

                try:
                    for name in old_tools:
                        if self.event_bus:
                            await self.event_bus.emit_with_hooks(
                                EventType.MCP_TOOL_UNREGISTER,
                                {"server_name": server_name, "tool_name": name},
                                source="mcp_integration",
                            )
                    tools = await connection.list_tools()
                except Exception:
                    await fail_refresh()
                    return
                if (
                    generation != getattr(self, "_connection_generation", 0)
                    or _tool_monitor_lost(connection)
                ):
                    return
                remote = self.mcp_servers.get(server_name, {}).get("type") == "http"
                try:
                    refreshed = await self._publish_mcp_tools(
                        server_name, command, connection, tools, generation, remote, refresh=True
                    )
                except Exception:
                    await fail_refresh()
                    return
                if self.server_errors.get(server_name) in {
                    "identity_check_unavailable", "tool_identity_collision", "server_stop_failed",
                    "change_notifications_unavailable",
                }:
                    if self.server_connections.get(server_name) is connection:
                        self.server_connections.pop(server_name, None)
                    await self._refresh_native_tools_after_reload()
                    return
                await self._finish_connected_server(server_name, refreshed)

    async def _publish_mcp_tools(
        self, server_name: str, command: str, connection: Any, tools: Any,
        generation: int, remote: bool, *, refresh: bool = False,
    ) -> List[Dict[str, Any]]:
        errors = self.server_errors

        async def superseded() -> bool:
            if generation == getattr(self, "_connection_generation", 0):
                return False
            await self._close_mcp_connection(server_name, connection)
            self._active_connections.discard(connection)
            return True

        if not isinstance(tools, list):
            logger.warning("MCP server %s returned a non-list tool set", server_name)
            tools = []

        async def report_identity_error(code: str) -> None:
            errors[server_name] = code
            message = (
                "MCP identity checks are unavailable" if code == "identity_check_unavailable"
                else "MCP server tools have conflicting identities"
            )
            logger.warning(message)
            if not await self._close_mcp_connection(server_name, connection):
                message = "MCP server did not stop after rejection"
            self._active_connections.discard(connection)
            if self.event_bus:
                try:
                    await self.event_bus.emit_with_hooks(
                        EventType.MCP_SERVER_ERROR,
                        {"server_name": server_name, "error": message},
                        source="mcp_integration",
                    )
                except Exception:
                    logger.warning("Could not publish an MCP connection error")

        # Validate the whole identity set before publishing any registration.
        # A conflicting wire alias must not replace another server's tool or
        # leave this connection partially visible.
        identity_guard = MCPIdentityIndex({}, getattr(self, "_executor_reserved_tool_names", ()))
        pending = getattr(self, "_pending_tool_aliases", None)
        if pending is None:
            pending = self._pending_tool_aliases = {}
        aliases: Dict[str, Dict[str, Any]] = {}
        for tool in tools:
            if not isinstance(tool, dict) or not _safe_mcp_name(tool.get("name")):
                continue
            if _normalize_mcp_input_schema(tool.get("inputSchema")) is None:
                continue
            if not identity_guard.available:
                await report_identity_error("identity_check_unavailable")
                return []
            alias = _mcp_tool_id(server_name, command, tool["name"])
            if alias in aliases and aliases[alias] == tool:
                continue
            if alias in aliases or alias in self.tool_registry or alias in pending or identity_guard.is_reserved(alias):
                await report_identity_error("tool_identity_collision")
                return []
            aliases[alias] = tool

        valid_tools: List[Dict[str, Any]] = []
        staged: Dict[str, Dict[str, Any]] = {}
        events: List[Dict[str, Any]] = []
        for tool in tools:
            if not isinstance(tool, dict):
                logger.warning("Skipping malformed MCP tool from %s", server_name)
                continue

            tool_name = tool.get("name")
            input_schema = _normalize_mcp_input_schema(tool.get("inputSchema"))
            if not _safe_mcp_name(tool_name):
                logger.warning("Skipping MCP tool with unsafe name from %s", server_name)
                continue
            if input_schema is None:
                logger.warning(
                    "Skipping MCP tool %s from %s with invalid inputSchema",
                    tool_name,
                    server_name,
                )
                continue

            description = tool.get("description", "")
            if description is None:
                description = ""
            elif not isinstance(description, str):
                description = str(description)

            annotations = tool.get("annotations")
            annotation_title = annotations.get("title") if isinstance(annotations, dict) else None
            label = tool.get("title") or annotation_title or tool_name
            if not isinstance(label, str) or not label.strip():
                label = tool_name
            label = "".join("�" if unicodedata.category(char) in {"Cc", "Cf", "Cs"} else char for char in label)
            if len(label) > 256:
                label = label[:255] + "…"

            exposed_name = _mcp_tool_id(server_name, command, tool_name)
            if exposed_name in staged:
                continue
            canonical_name = make_canonical_mcp_name(server_name, tool_name)
            registered_tool = {
                **tool,
                "name": exposed_name,
                "inputSchema": input_schema,
            }
            staged[exposed_name] = {
                "server": server_name,
                "remote_name": tool_name,
                "canonical_name": canonical_name,
                "display_name": label,
                "definition": {
                    "name": exposed_name,
                    "description": description,
                    "parameters": input_schema,
                },
                "enabled": True,
            }
            valid_tools.append(registered_tool)
            events.append({
                "tool_name": exposed_name,
                "server_name": server_name,
                "canonical_name": canonical_name,
                "mcp_tool_name": tool_name,
                "definition": registered_tool,
            })

        def identity_error() -> str | None:
            combined = dict(self.tool_registry)
            combined.update({alias: entry[1] for alias, entry in pending.items()})
            combined.update(staged)
            index = MCPIdentityIndex(combined, getattr(self, "_executor_reserved_tool_names", ()))
            if combined and not index.available:
                return "identity_check_unavailable"
            if any(index.resolve(alias) != (alias, False) for alias in combined):
                return "tool_identity_collision"
            return None

        error_code = identity_error()
        if error_code:
            await report_identity_error(error_code)
            return []

        # Reserve the entire identity set before yielding to lifecycle hooks.
        # A pending connection is not visible to tool callers.
        for alias, record in staged.items():
            pending[alias] = (connection, record)

        def rollback() -> None:
            if self.server_connections.get(server_name) is connection:
                self.server_connections.pop(server_name, None)
            self._active_connections.discard(connection)
            for alias, record in staged.items():
                if self.tool_registry.get(alias) is record:
                    self.tool_registry.pop(alias, None)

        async def notify_disconnect() -> None:
            if self.event_bus:
                try:
                    await self.event_bus.emit_with_hooks(
                        EventType.MCP_SERVER_DISCONNECT,
                        {"server_name": server_name, "name": server_name},
                        source="mcp_integration",
                    )
                except Exception:
                    logger.warning("Could not publish an MCP disconnect")

        async def report_subscription_loss() -> None:
            rollback()
            errors[server_name] = "change_notifications_unavailable"
            stopped = await self._close_mcp_connection(server_name, connection)
            if self.event_bus:
                try:
                    await self.event_bus.emit_with_hooks(
                        EventType.MCP_SERVER_ERROR,
                        {"server_name": server_name, "error": (
                            "MCP tool change monitoring stopped" if stopped else "MCP server did not stop"
                        )},
                        source="mcp_integration",
                    )
                except Exception:
                    logger.warning("Could not publish an MCP connection error")

        connected_event_started = False
        try:
            if self.event_bus and not refresh:
                connected_event_started = True
                await self.event_bus.emit_with_hooks(
                    EventType.MCP_SERVER_CONNECTED,
                    {"server_name": server_name, "command": "remote HTTP" if remote else command},
                    source="mcp_integration",
                )
            if await superseded():
                rollback()
                if connected_event_started:
                    await notify_disconnect()
                return []
            if not connection.initialized:
                rollback()
                self.start_errors[server_name] = _STOPPED
                await self._close_mcp_connection(server_name, connection)
                if self.event_bus:
                    await self.event_bus.emit_with_hooks(
                        EventType.MCP_SERVER_ERROR,
                        {"server_name": server_name, "error": _STOPPED},
                        source="mcp_integration",
                    )
                return []
            if _tool_monitor_lost(connection):
                await report_subscription_loss()
                return []
            error_code = identity_error()
            if any(
                alias in self.tool_registry or pending.get(alias, (None,))[0] is not connection
                for alias in staged
            ) or error_code:
                rollback()
                if connected_event_started:
                    await notify_disconnect()
                await report_identity_error(error_code or "tool_identity_collision")
                return []
            # Recheck ownership and publish without a competing tracked write.
            # No await is allowed while holding the mutation lock.
            with self._mcp_mutations.publication(server_name):
                self.tool_registry.update(staged)
                self.server_connections[server_name] = connection
                self._active_connections.discard(connection)
            if staged:
                logger.info("Registered %s MCP tools", len(staged))
            for event in events:
                if _tool_monitor_lost(connection):
                    await report_subscription_loss()
                    return []
                if self.event_bus:
                    await self.event_bus.emit_with_hooks(
                        EventType.MCP_TOOL_REGISTER, event, source="mcp_integration"
                    )
                if await superseded():
                    rollback()
                    if connected_event_started:
                        await notify_disconnect()
                    return []
        except BaseException:
            rollback()
            try:
                await self._close_mcp_connection(server_name, connection)
            finally:
                if connected_event_started:
                    await notify_disconnect()
            raise
        finally:
            for alias in aliases:
                if pending.get(alias, (None,))[0] is connection:
                    pending.pop(alias, None)

        return valid_tools

    async def _discover_local_servers(self, discovered: Dict):
        """Discover locally running MCP servers."""
        # Check common MCP server locations
        common_paths = [
            Path.home() / ".mcp" / "servers",
            Path("/usr/local/mcp/servers"),
            self.workspace / ".mcp" / "servers",
        ]

        for path in common_paths:
            if path.exists():
                for server_dir in path.iterdir():
                    if server_dir.is_dir():
                        manifest = server_dir / "manifest.json"
                        if manifest.exists():
                            try:
                                with open(manifest, "r") as f:
                                    server_info = json.load(f)
                                    server_name = server_info.get(
                                        "name", server_dir.name
                                    )
                                    if not _safe_mcp_name(server_name):
                                        logger.warning("Skipping local MCP server with unsafe name")
                                        continue
                                    discovered[server_name] = {
                                        "name": server_name,
                                        "path": str(server_dir),
                                        "manifest": server_info,
                                        "status": "local",
                                    }
                                    logger.info(
                                        f"Discovered local MCP server: {server_name}"
                                    )
                            except Exception as e:
                                logger.warning(
                                    "Failed to load manifest from %r: %s", str(server_dir), e
                                )

    async def _validate_server(self, server_config: Dict) -> bool:
        """Validate that an MCP server is accessible.

        Args:
            server_config: Server configuration dictionary

        Returns:
            True if server is accessible, False otherwise
        """
        # Basic validation - can be extended with actual connection test
        required_fields = (
            ["command"] if server_config.get("type") == "stdio" else ["url"]
        )
        return all(field in server_config for field in required_fields)

    async def _get_server_capabilities(self, server_config: Dict) -> List[str]:
        """Get capabilities of an MCP server.

        Args:
            server_config: Server configuration dictionary

        Returns:
            List of server capabilities
        """
        capabilities = []

        # For stdio servers, we can query capabilities
        if server_config.get("type") == "stdio":
            try:
                command = self._command_from_config(server_config)
                if not command:
                    return capabilities or ["unknown"]
                result = await self._execute_server_command(command, "--list-tools")
                if result:
                    # Parse tool list from output
                    tools = result.split("\n")
                    capabilities.extend([t.strip() for t in tools if t.strip()])
            except Exception as e:
                logger.warning(f"Failed to get server capabilities: {e}")

        return capabilities or ["unknown"]

    async def register_mcp_tool(
        self, tool_name: str, server: str, tool_definition: Optional[Dict] = None
    ) -> bool:
        """Register an MCP tool for LLM use.

        Args:
            tool_name: Name of the tool
            server: Server providing the tool
            tool_definition: Optional tool definition/schema

        Returns:
            True if registration successful
        """
        try:
            if not _safe_mcp_name(tool_name) or not _safe_mcp_name(server):
                return False
            config = self.mcp_servers.get(server, {})
            endpoint = config.get("url") if config.get("type") == "http" else self._command_from_config(config)
            alias = _mcp_tool_id(server, endpoint or "", tool_name)
            existing = self.tool_registry.get(alias)
            guard = MCPIdentityIndex({}, getattr(self, "_executor_reserved_tool_names", ()))
            if alias in getattr(self, "_pending_tool_aliases", {}) or guard.is_reserved(alias) or (
                existing is not None
                and (existing.get("server") != server or existing.get("remote_name") != tool_name)
            ):
                logger.warning("Skipped an MCP tool with a conflicting identity")
                return False
            definition = dict(tool_definition or {})
            if "name" in definition:
                definition["name"] = alias
            record = {
                "server": server,
                "remote_name": tool_name,
                "canonical_name": make_canonical_mcp_name(server, tool_name),
                "display_name": tool_name,
                "definition": definition,
                "enabled": True,
            }
            combined = dict(self.tool_registry)
            combined.update({name: item[1] for name, item in getattr(self, "_pending_tool_aliases", {}).items()})
            combined[alias] = record
            index = MCPIdentityIndex(combined, getattr(self, "_executor_reserved_tool_names", ()))
            if any(index.resolve(name) != (name, False) for name in combined):
                logger.warning("Skipped an MCP tool with a conflicting identity")
                return False
            self.tool_registry[alias] = record
            logger.info(f"Registered MCP tool: {tool_name} from {server}")
            return True
        except Exception as e:
            logger.error(f"Failed to register MCP tool {tool_name}: {e}")
            return False

    async def call_mcp_tool(
        self,
        tool_name: str,
        params: Dict[str, Any],
        timeout: float | None = None,
    ) -> Dict[str, Any]:
        """Execute an MCP tool call using proper MCP protocol.

        Args:
            tool_name: Name of the tool to execute
            params: Parameters for the tool
            timeout: Optional per-call timeout in seconds

        Returns:
            Tool execution result
        """
        if not self._mcp_enabled():
            return {"error": "MCP is disabled for this process"}

        resolved_name, ambiguous = resolve_mcp_name(
            self.tool_registry, tool_name, getattr(self, "_executor_reserved_tool_names", ())
        )
        if ambiguous:
            return {"error": "MCP tool name is ambiguous; use mcp:server:tool"}
        if resolved_name is None:
            return {
                "error": f"Tool '{tool_name}' not found",
                "available_tools": list(self.tool_registry.keys()),
            }

        tool_name = resolved_name
        tool_info = self.tool_registry[tool_name]
        server_name = tool_info["server"]

        if not tool_info["enabled"]:
            return {"error": f"Tool '{tool_name}' is disabled"}
        if not self._mcp_tool_allowed_now(tool_name):
            return {"error": f"Tool '{tool_name}' is not permitted"}

        original_tool = tool_info
        tool_snapshot = copy.deepcopy(tool_info)
        original_connection = self.server_connections.get(server_name)

        # Emit tool call pre event
        if self.event_bus:
            await self.event_bus.emit_with_hooks(
                EventType.MCP_TOOL_CALL_PRE,
                {"tool_name": tool_name, "server_name": server_name, "params": params,
                 "canonical_name": canonical_mcp_name(tool_name, tool_info),
                 "mcp_tool_name": tool_info.get("remote_name", tool_name)},
                source="mcp_integration",
            )

        if (
            self.tool_registry.get(tool_name) is not original_tool
            or original_tool != tool_snapshot
            or self.server_connections.get(server_name) is not original_connection
        ):
            return {"error": f"Tool '{tool_name}' is no longer available"}

        # Get active connection
        connection = self.server_connections.get(server_name)
        if not connection or not connection.initialized:
            # Try to reconnect
            server_config = self.mcp_servers.get(server_name, {})
            command = (
                server_config.get("url") if server_config.get("type") == "http"
                else self._command_from_config(server_config)
            )
            if command:
                await self._connect_and_list_tools(server_name, command)
                connection = self.server_connections.get(server_name)

            if not connection or not connection.initialized:
                error_result = {
                    "error": f"No active connection to server '{server_name}'"
                }
                # Emit error event
                if self.event_bus:
                    await self.event_bus.emit_with_hooks(
                        EventType.MCP_SERVER_ERROR,
                        {"server_name": server_name, "error": "No active connection"},
                        source="mcp_integration",
                    )
                return error_result

            # Reconnection can replace a server definition and its tool set.
            # Never dispatch an old tool identity against the new connection.
            tool_info = self.tool_registry.get(tool_name)
            if not tool_info or tool_info != tool_snapshot or tool_info.get("server") != server_name:
                return {"error": f"Tool '{tool_name}' is no longer available"}

        if (
            self.tool_registry.get(tool_name) is not tool_info
            or tool_info != tool_snapshot
            or self.server_connections.get(server_name) is not connection
            or not tool_info.get("enabled", False)
            or _tool_monitor_lost(connection)
            or not self._mcp_tool_allowed_now(tool_name)
        ):
            return {"error": f"Tool '{tool_name}' is no longer available"}

        try:
            result = await connection.call_tool(
                tool_info.get("remote_name", tool_name), params, timeout=timeout
            )
            logger.info(f"Executed MCP tool: {tool_name}")

            # Emit tool call post event
            if self.event_bus:
                await self.event_bus.emit_with_hooks(
                    EventType.MCP_TOOL_CALL_POST,
                    {
                        "tool_name": tool_name,
                        "server_name": server_name,
                        "canonical_name": canonical_mcp_name(tool_name, tool_info),
                        "mcp_tool_name": tool_info.get("remote_name", tool_name),
                        "result": result,
                    },
                    source="mcp_integration",
                )

            return result
        except Exception as e:
            is_remote = self.mcp_servers.get(server_name, {}).get("type") == "http"
            error = (
                "Remote MCP tool call returned no usable result; the outcome may be unknown"
                if is_remote else str(e)
            )
            logger.error("Failed to execute MCP tool %s: %s", tool_name, error)

            error_result = {"error": error}

            # Emit error event
            if self.event_bus:
                await self.event_bus.emit_with_hooks(
                    EventType.MCP_SERVER_ERROR,
                    {
                        "server_name": server_name,
                        "tool_name": tool_name,
                        "error": error,
                    },
                    source="mcp_integration",
                )

            return error_result

    async def _execute_stdio_tool(
        self, server_config: Dict, tool_name: str, params: Dict
    ) -> Dict[str, Any]:
        """Execute a tool via stdio MCP server.

        Args:
            server_config: Server configuration
            tool_name: Tool to execute
            params: Tool parameters

        Returns:
            Tool execution result
        """
        command = self._command_from_config(server_config) or ""
        if not command:
            return {"error": "No command specified for stdio server"}

        # Validate tool_name to prevent command injection
        # Only allow alphanumeric, underscore, hyphen, and dot
        if not re.match(r"^[a-zA-Z0-9_\-\.]+$", tool_name):
            return {"error": f"Invalid tool name: {tool_name}"}

        # Build command as list (safer than shell=True)
        # Parse the command string and add tool arguments
        try:
            command_parts = split_command(command)
        except ValueError as e:
            return {"error": f"Invalid command format: {e}"}

        command_parts.extend(["--tool", tool_name])

        # Add parameters as JSON input
        input_json = json.dumps(params)

        def run_subprocess():
            """Run subprocess in thread to avoid blocking event loop."""
            return subprocess.run(
                command_parts,
                shell=False,
                input=input_json,
                capture_output=True,
                text=True,
                timeout=30,
            )

        try:
            # Run blocking subprocess in executor to not freeze event loop
            loop = _get_loop()
            result = await loop.run_in_executor(None, run_subprocess)

            if result.returncode == 0:
                # Try to parse JSON output
                try:
                    return json.loads(result.stdout)  # type: ignore[no-any-return]
                except json.JSONDecodeError:
                    return {"output": result.stdout}
            else:
                return {
                    "error": result.stderr
                    or f"Tool exited with code {result.returncode}"
                }

        except subprocess.TimeoutExpired:
            return {"error": "Tool execution timed out"}
        except Exception as e:
            return {"error": f"Failed to execute tool: {e}"}

    async def _execute_http_tool(
        self, server_config: Dict, tool_name: str, params: Dict
    ) -> Dict[str, Any]:
        """Execute a tool via HTTP MCP server.

        Args:
            server_config: Server configuration
            tool_name: Tool to execute
            params: Tool parameters

        Returns:
            Tool execution result
        """
        # This would implement HTTP-based MCP tool calls
        # For now, return a placeholder
        return {
            "status": "not_implemented",
            "message": "HTTP MCP servers not yet implemented",
        }

    async def _execute_server_command(self, command: str, *args) -> Optional[str]:
        """Execute a server command and return output.

        Args:
            command: Base command to execute
            *args: Additional arguments

        Returns:
            Command output or None if failed
        """
        try:
            full_command = [command] + list(args)
            result = subprocess.run(
                full_command, capture_output=True, text=True, timeout=5
            )
            if result.returncode == 0:
                return result.stdout
            return None
        except Exception as e:
            logger.warning(f"Failed to execute server command: {e}")
            return None

    def list_available_tools(self) -> List[Dict[str, Any]]:
        """List all available MCP tools.

        Returns:
            List of available tools with their information
        """
        if not self._mcp_enabled():
            return []

        tools = []
        for tool_name, tool_info in self.tool_registry.items():
            tools.append(
                {
                    "name": tool_name,
                    "server": tool_info["server"],
                    "enabled": tool_info["enabled"],
                    "definition": tool_info.get("definition", {}),
                }
            )
        return tools

    def get_tool_definitions_for_api(self) -> List[Dict[str, Any]]:
        """Convert MCP and built-in tools to API tool schema format.

        Returns generic format that adapters (OpenAI/Anthropic) auto-convert:
        - OpenAI wraps in: {type: "function", function: {...}}
        - Anthropic uses: {name, description, input_schema}

        Returns:
            List of tool definitions in generic API format
        """
        tools = []
        mcp_enabled = self._mcp_enabled()
        bundle_scope = self._get_live_mcp_bundle_tool_scope() if mcp_enabled else None
        run_scope = getattr(self, "_run_tools", None) if mcp_enabled else None
        plugin_scope = get_agent_tool_scope(None) if mcp_enabled else None
        allowed_scopes = [set(scope) for scope in (bundle_scope, run_scope, plugin_scope) if scope is not None]
        mcp_tool_entries = self.tool_registry.items() if mcp_enabled else ()
        identity_index = (
            MCPIdentityIndex(self.tool_registry, getattr(self, "_executor_reserved_tool_names", ()))
            if mcp_enabled else None
        )

        # Add MCP tools from registry
        for tool_name, tool_info in mcp_tool_entries:
            assert identity_index is not None
            if not tool_info.get("enabled", True):
                continue

            if identity_index.resolve(tool_name) != (tool_name, False):
                continue
            if (
                any(not identity_index.allows(scope, tool_name) for scope in allowed_scopes)
            ):
                continue

            definition = tool_info.get("definition", {})
            if not isinstance(definition, dict):
                logger.warning(
                    "Skipping MCP tool %s with malformed definition", tool_name
                )
                continue

            raw_parameters = definition.get("parameters")
            if raw_parameters is None:
                raw_parameters = definition.get("inputSchema")
            parameters = _normalize_mcp_input_schema(raw_parameters)
            if parameters is None:
                logger.warning(
                    "Skipping MCP tool %s with invalid input schema", tool_name
                )
                continue

            tools.append(
                {
                    "name": tool_name,
                    "description": str(
                        definition.get("description", f"MCP tool: {tool_name}") or ""
                    ),
                    "parameters": parameters,
                }
            )

        mcp_tool_count = len(tools)

        # Add built-in tools from unified registry
        registry_tools = self._get_registry_tools()
        if registry_tools is not None:
            tools.extend(registry_tools)
        else:
            logger.warning(
                "Registry tools unavailable and no fallback — skipping built-in tools"
            )

        logger.debug(
            f"Prepared {len(tools)} tools for API ({mcp_tool_count} MCP + built-ins)"
        )
        return tools

    def set_executor_bundle_scope(self, allowed_tools: Optional[List[str]]) -> None:
        """Keep provider exposure aligned with the executor's live bundle."""
        self._executor_bundle_scope = list(allowed_tools) if allowed_tools is not None else None

    def _mcp_tool_allowed_now(self, tool_name: str) -> bool:
        """Recheck every live MCP scope immediately before dispatch."""
        try:
            index = MCPIdentityIndex(self.tool_registry, getattr(self, "_executor_reserved_tool_names", ()))
            checker = getattr(self, "_executor_scope_checker", None)
            if callable(checker):
                return index.available and checker(tool_name)
            scopes = (
                self._get_live_mcp_bundle_tool_scope(),
                getattr(self, "_run_tools", None),
                get_agent_tool_scope(None),
            )
            return index.available and all(index.allows(set(scope), tool_name) for scope in scopes if scope is not None)
        except Exception:
            logger.warning("Could not verify the current MCP tool scope")
            return False

    def set_executor_scope_checker(self, checker: Any) -> None:
        """Use the active executor's live policy when dispatching MCP tools."""
        self._executor_scope_checker = checker

    def set_executor_mcp_bundle_scope(self, allowed_tools: Optional[List[str]]) -> None:
        """Preserve the agent's MCP scope separately from plugin limits."""
        self._executor_mcp_bundle_scope = list(allowed_tools) if allowed_tools is not None else None

    def set_executor_reserved_tool_names(self, names: Any) -> None:
        """Prevent plugin tool names from acting as MCP permission aliases."""
        self._executor_reserved_tool_names = set(names)

    def _get_live_mcp_bundle_tool_scope(self) -> Optional[List[str]]:
        if hasattr(self, "_executor_mcp_bundle_scope"):
            return self._executor_mcp_bundle_scope
        scope = self._get_live_bundle_tool_scope()
        return getattr(scope, "mcp_bundle", scope)

    def _get_live_bundle_tool_scope(self) -> Optional[List[str]]:
        if hasattr(self, "_executor_bundle_scope"):
            return self._executor_bundle_scope
        agent_manager = getattr(self, "_agent_manager", None)
        active_agent = agent_manager.get_active_agent() if agent_manager else None
        return get_agent_tool_scope(active_agent)

    def _get_bundle_tool_list(self) -> Optional[List[str]]:
        """Get the list of built-in tool names allowed by the live bundle.

        Returns None if no bundle is active (legacy: grant all tools).
        Returns a list of canonical tool names (hyphenated) from the
        bundle's agent.json "tools" field.
        """
        tools = self._get_live_bundle_tool_scope()
        plugin_tools = get_agent_tool_scope(None)
        if plugin_tools is not None:
            tools = list(plugin_tools) if tools is None else [name for name in tools if name in plugin_tools]

        # The per-run CLI scope only narrows the bundle's declared list.
        run_tools = getattr(self, "_run_tools", None)
        if run_tools is None:
            return tools
        if tools is None:
            return list(run_tools)
        return [name for name in tools if name in run_tools]

    def set_run_tool_scope(self, allowed_tools: Optional[List[str]]) -> None:
        """Set a per-run scope used when exposing native tool schemas."""
        if allowed_tools is not None and "*" in allowed_tools:
            allowed_tools = None
        self._run_tools = list(allowed_tools) if allowed_tools is not None else None

    def room_reply_schema(self) -> dict[str, Any] | None:
        """A room invitation adds one control channel to the role, within run limits."""
        from .tool_registry import get_registry

        if not room_reply_allowed_by_run(self._run_tools):
            return None
        config = getattr(self, "config", None)
        if config and not config.get("kollabor.tool_registry.use_registry", True):
            return None
        tool = get_registry().get("room-reply")
        return tool.to_json_schema() if tool and tool.expose_native else None

    def _get_registry_tools(self) -> Optional[List[Dict[str, Any]]]:
        """Get built-in tools from the unified tool registry.

        Returns None if the registry is not available (falls back
        to hardcoded definitions). Returns a list of generic tool
        dicts compatible with OpenAI/Anthropic adapters.

        Enabled by default. Set config kollabor.tool_registry.use_registry
        to False to fall back to hardcoded definitions.
        """
        try:
            config = getattr(self, 'config', None)
            use_registry = (
                config.get("kollabor.tool_registry.use_registry", True)
                if config
                else True
            )
            if not use_registry:
                return None

            from kollabor_agent.tool_registry import get_registry

            registry = get_registry()

            # Scope to bundle tools if available
            allowed = self._get_bundle_tool_list()
            if allowed is not None:
                tools = registry.get_for_bundle(allowed)
            else:
                tools = registry.list()

            result = []
            for tool in tools:
                if not tool.expose_native:
                    continue
                schema = tool.to_json_schema()
                result.append({
                    "name": schema["name"],
                    "description": schema["description"],
                    "parameters": schema["parameters"],
                })
            return result
        except Exception as e:
            logger.warning(f"Registry tools unavailable, falling back: {e}")
            return None


    # NOTE: _get_file_operation_tools() removed — all built-in tool
    # definitions now come from the unified tool registry via
    # _get_registry_tools(). See tool_definitions/ package.

    def enable_tool(self, tool_name: str) -> bool:
        """Enable an MCP tool.

        Args:
            tool_name: Name of the tool to enable

        Returns:
            True if tool was enabled
        """
        resolved, ambiguous = resolve_mcp_name(
            self.tool_registry, tool_name, getattr(self, "_executor_reserved_tool_names", ())
        )
        if resolved is not None and not ambiguous:
            self.tool_registry[resolved]["enabled"] = True
            logger.info(f"Enabled MCP tool: {tool_name}")
            return True
        return False

    def disable_tool(self, tool_name: str) -> bool:
        """Disable an MCP tool.

        Args:
            tool_name: Name of the tool to disable

        Returns:
            True if tool was disabled
        """
        resolved, ambiguous = resolve_mcp_name(
            self.tool_registry, tool_name, getattr(self, "_executor_reserved_tool_names", ())
        )
        if resolved is not None and not ambiguous:
            self.tool_registry[resolved]["enabled"] = False
            logger.info(f"Disabled MCP tool: {tool_name}")
            return True
        return False

    async def shutdown(self):
        """Shutdown MCP integration and close all server connections."""
        self._connection_generation = getattr(self, "_connection_generation", 0) + 1
        getattr(self, "_pending_tool_aliases", {}).clear()
        attempts = list(getattr(self, "_oauth_attempts", {}))
        if attempts:
            await asyncio.gather(
                *(self.cancel_mcp_authorization(attempt) for attempt in attempts),
                return_exceptions=True,
            )
        connections = list(self.server_connections.items())
        active = list(self._active_connections)
        servers_to_revoke = (
            {server_name for server_name, _connection in connections}
            | getattr(self, "_servers_with_dynamic_grants", set())
            | getattr(self, "_pending_mcp_revocations", set())
        )
        for server_name in servers_to_revoke:
            await self._revoke_mcp_session_grants(server_name)
        self.server_connections.clear()
        self._active_connections.clear()
        self.tool_registry.clear()
        self._mark_oauth_disconnected()
        for server_name, connection in connections:
            try:
                # Emit MCP_SERVER_DISCONNECT for config hooks
                if self.event_bus:
                    await self.event_bus.emit_with_hooks(
                        EventType.MCP_SERVER_DISCONNECT,
                        {"server_name": server_name, "name": server_name},
                        source="mcp_integration",
                    )
            except Exception as e:
                logger.warning(
                    "Error emitting MCP disconnect hook for %s: %s", server_name, e
                )

            if await self._close_mcp_connection(server_name, connection):
                logger.debug(f"Closed MCP server connection: {server_name}")

        registered_ids = {id(connection) for _, connection in connections}
        for connection in active:
            if id(connection) in registered_ids:
                continue
            server_name = getattr(connection, "server_name", None)
            if _safe_mcp_name(server_name):
                await self._close_mcp_connection(server_name, connection)
            else:
                try:
                    await connection.close()
                except Exception:
                    logger.warning("Error closing in-progress MCP connection")
        for server_name in list(getattr(self, "_pending_mcp_cleanup", {})):
            await self._reconcile_mcp_cleanup(server_name)
        logger.info("MCP Integration shutdown complete")
