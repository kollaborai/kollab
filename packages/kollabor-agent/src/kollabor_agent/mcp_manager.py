"""MCP (Model Context Protocol) configuration management.

Provides pure business logic for MCP server management without UI dependencies.
This can be used by command handlers, plugins, or any code that needs to
manage MCP configuration.

Separated from mcp_command.py to enable reusability across the codebase.
"""

import json
import logging
import os
import tempfile
from contextlib import ExitStack
from pathlib import Path
from typing import Any, Dict, List, Optional

from kollabor_config.config_utils import get_config_directory, resolve_global_path

from .mcp_config_redaction import redact_url
from .mcp_config_store import mcp_config_lock
from .mcp_connection_lease import (
    MCP_OWNERSHIP_CHANGED_MESSAGE,
    MCPConnectionBusy,
    MCPConnectionOwnershipChanged,
    MCPConnectionRegistry,
    MCPStoredCredentialsExist,
)
from .mcp_integration import MCPIntegration
from .mcp_url_secret import MCPQueryStorageUnavailable, protect_url_query, redact_stored_query, resolve_url_query

logger = logging.getLogger(__name__)
_UNSPECIFIED = object()


def _guard_definition_change(
    guards: ExitStack, name: str, old: Any, replacement: Any,
) -> None:
    if old == replacement or not isinstance(old, dict) or old.get("type") != "http":
        return
    try:
        old_url = resolve_url_query(old).get("url")
        if not isinstance(old_url, str) or not old_url:
            raise ValueError
        if (isinstance(replacement, dict) and replacement.get("type") == "http"
                and replacement.get("url") in (old_url, redact_url(old_url)[0])):
            return
        registry = MCPConnectionRegistry(get_config_directory() / "oauth", name, old_url)
        guards.enter_context(registry.try_definition_change())
        if registry.credentials_may_exist():
            raise MCPStoredCredentialsExist
    except MCPConnectionBusy:
        raise ValueError("Disconnect active MCP sessions before changing the server") from None
    except MCPConnectionOwnershipChanged:
        raise ValueError(MCP_OWNERSHIP_CHANGED_MESSAGE) from None
    except MCPStoredCredentialsExist:
        raise ValueError("Remove the saved MCP sign-in before changing the server") from None
    except MCPQueryStorageUnavailable:
        raise ValueError("The secure MCP URL query is unavailable") from None
    except (OSError, ValueError, RuntimeError):
        raise ValueError("MCP connection coordination is unavailable") from None


def _masked_entry(entry: Dict[str, Any]) -> Dict[str, Any]:
    """Copy of a server entry with env values masked (an empty value stays empty)."""
    masked = redact_stored_query(entry)
    masked["has_client_registration"] = bool(masked.pop("client_registration_ref", None))
    if isinstance(entry.get("env"), dict):
        masked["env"] = {key: "***" if value else "" for key, value in entry["env"].items()}
    if isinstance(masked.get("url"), str):
        masked["url"], has_userinfo = redact_url(masked["url"])
        if has_userinfo:
            masked["url_requires_reentry"] = True
    return masked


def _protect_entry(entry: Dict[str, Any], previous: Dict[str, Any] | None = None) -> Dict[str, Any]:
    result = dict(entry)
    result.pop("client_registration_ref", None)
    result.pop("has_client_registration", None)
    result.pop("connection_revision", None)
    result.pop("url_requires_reentry", None)
    registration = (previous or {}).get("client_registration_ref")
    if registration:
        if result.get("type") != "http" or not isinstance(result.get("url"), str):
            raise ValueError("Remove the registered client before changing the transport")
        old_url = resolve_url_query(previous or {}).get("url")
        visible_old, has_userinfo = redact_url(old_url) if isinstance(old_url, str) else (None, True)
        if not isinstance(old_url, str) or has_userinfo or result["url"] not in (old_url, visible_old):
            raise ValueError("Remove the registered client before changing the server URL")
        if MCPIntegration.__new__(MCPIntegration)._validate_server_config("server", {"type": "http", "url": old_url}):
            raise ValueError("Remove the registered client before changing the server URL")
        if previous and previous.get("url_query_secret"):
            result["url"] = previous["url"]
            result["url_query_secret"] = previous["url_query_secret"]
        else:
            result.pop("url_query_secret", None)
            result["url"], ref = protect_url_query(old_url, previous)
            if ref is not None:
                result["url_query_secret"] = ref
        result["client_registration_ref"] = registration
        return result
    if result.get("type") != "http" or not isinstance(result.get("url"), str):
        result.pop("url_query_secret", None)
        return result
    if (previous and result.get("url_query_secret") == previous.get("url_query_secret")
            and previous.get("url_query_secret") and result["url"] == previous.get("url")):
        return result
    result.pop("url_query_secret", None)
    result["url"], ref = protect_url_query(result["url"], previous)
    if ref is not None:
        result["url_query_secret"] = ref
    return result


class MCPManager:
    """Manages MCP server configuration and state.

    Provides pure business logic for:
    - Loading/saving MCP configuration files
    - Enabling/disabling servers
    - Testing server connections
    - Listing servers and tools

    This class has NO UI dependencies and can be used from any context.
    """

    def __init__(
        self,
        mcp_dir: Optional[Path] = None,
        example_config_path: Optional[Path] = None,
    ):
        """Initialize MCP manager.

        Args:
            mcp_dir: Directory for MCP configuration (defaults to ~/.kollab/mcp)
            example_config_path: Path to example configuration file
        """
        self.mcp_dir = mcp_dir or resolve_global_path("mcp")
        self.config_path = self.mcp_dir / "mcp_settings.json"
        self.example_config_path = example_config_path or (
            Path.cwd() / "docs" / "mcp" / "mcp_settings.example.json"
        )

    def ensure_directory(self) -> None:
        """Ensure MCP configuration directory exists."""
        self.mcp_dir.mkdir(parents=True, exist_ok=True)

    def load_example_config(self) -> Optional[Dict]:
        """Load example configuration.

        Returns:
            Example config dict or None if not found
        """
        if not self.example_config_path.exists():
            logger.warning(f"Example config not found: {self.example_config_path}")
            return None

        try:
            with open(self.example_config_path, "r") as f:
                return json.load(f)  # type: ignore[no-any-return]
        except Exception as e:
            logger.error(f"Error loading example config: {e}")
            return None

    def load_config(self) -> Optional[Dict]:
        """Load current MCP configuration.

        Returns:
            Current config dict or None if not exists
        """
        if not self.config_path.exists():
            return None

        try:
            with open(self.config_path, "r") as f:
                return json.load(f)  # type: ignore[no-any-return]
        except Exception as e:
            logger.error(f"Error loading MCP config: {e}")
            return None

    def save_config(self, config: Dict, *, expected: Any = _UNSPECIFIED) -> None:
        """Save configuration to file.

        Args:
            config: Configuration dictionary to save

        Raises:
            IOError: If unable to write config file
        """
        with mcp_config_lock(self.mcp_dir), ExitStack() as guards:
            current = self._read_settings() if self.config_path.exists() else None
            if expected is not _UNSPECIFIED and current != expected:
                raise ValueError("MCP settings changed while editing; reload and try again")
            prepared = dict(config)
            servers = config.get("servers")
            if "servers" in config and (not isinstance(servers, dict)
                    or any(not isinstance(value, dict) for value in servers.values())):
                raise ValueError("MCP servers must be JSON objects")
            old_servers = (current or {}).get("servers", {})
            if not isinstance(old_servers, dict):
                old_servers = {}
            for name, old_entry in old_servers.items():
                replacement = servers.get(name) if isinstance(servers, dict) else None
                _guard_definition_change(guards, name, old_entry, replacement)
                if (isinstance(old_entry, dict) and old_entry.get("client_registration_ref")
                        and (not isinstance(servers, dict) or not isinstance(servers.get(name), dict))):
                    raise ValueError("Remove the registered client before deleting the server")
            if isinstance(servers, dict):
                prepared_servers = {}
                for name, entry in servers.items():
                    old_entry = old_servers.get(name)
                    if isinstance(entry, dict) and entry != old_entry:
                        entry = _protect_entry(entry, old_entry if isinstance(old_entry, dict) else None)
                    prepared_servers[name] = entry
                prepared["servers"] = prepared_servers
            self._write_settings(prepared)

        logger.info(f"MCP configuration saved to {self.config_path}")

    def _write_settings(self, config: Dict) -> None:
        """Replace mcp_settings.json atomically: temp file in the same folder, then os.replace."""
        self.ensure_directory()
        fd, tmp_name = tempfile.mkstemp(dir=self.mcp_dir, prefix=".mcp_settings.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(config, f, indent=2)
            os.replace(tmp_name, self.config_path)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise

    def _read_settings(self) -> Dict[str, Any]:
        """Read mcp_settings.json before a write. A broken file raises instead of being overwritten."""
        if not self.config_path.exists():
            return {}
        try:
            config = json.loads(self.config_path.read_text())
        except json.JSONDecodeError as exc:
            raise ValueError(f"{self.config_path} is not valid JSON; fix it before changing MCP servers") from exc
        if not isinstance(config, dict):
            raise ValueError(f"{self.config_path} must hold a JSON object")
        if "servers" in config:
            servers = config["servers"]
            if not isinstance(servers, dict) or any(not isinstance(value, dict) for value in servers.values()):
                raise ValueError("MCP servers must be JSON objects; fix the settings before changing them")
        return config

    def upsert_server(self, name: str, definition: Dict[str, Any], *, only_if_absent: bool = False) -> Dict[str, Any]:
        """Add or replace servers.<name>. The one writer Apps uses.

        Validates with MCPIntegration's rules and keeps every other key. ``only_if_absent`` refuses a name already
        in the file: another window may have saved a server under it since the caller looked.

        Returns:
            The saved entry with env values masked

        Raises:
            ValueError: definition breaks the rules, the name is taken (``new``), or the settings file is not
                valid JSON
        """
        # ponytail: the validator is an instance method that never reads self, so borrow
        # it without building an MCPIntegration. Make it a module function next time
        # mcp_integration.py is open.
        errors = MCPIntegration.__new__(MCPIntegration)._validate_server_config(name, definition)
        if errors:
            raise ValueError("; ".join(errors))
        with mcp_config_lock(self.mcp_dir), ExitStack() as guards:
            config = self._read_settings()
            entry = dict(definition)
            entry.pop("url_requires_reentry", None)
            entry.pop("url_query_secret", None)
            if only_if_absent and name in config.get("servers", {}):
                raise ValueError(f"An MCP server named {name} is already set up.")
            previous = config.get("servers", {}).get(name, {})
            previous = previous if isinstance(previous, dict) else {}
            _guard_definition_change(guards, name, previous, entry)
            if isinstance(entry.get("env"), dict) and isinstance(previous.get("env"), dict):
                entry["env"] = {
                    key: previous["env"][key] if value == "***" and key in previous["env"] else value
                    for key, value in entry["env"].items()
                }
            entry = _protect_entry(entry, previous)
            config.setdefault("servers", {})[name] = entry
            self._write_settings(config)
        logger.info(f"MCP server '{name}' saved")
        return _masked_entry(entry)

    def remove_server(self, name: str, *, expected: Any = _UNSPECIFIED) -> None:
        """Delete servers.<name>. Raises KeyError when it is not configured."""
        with mcp_config_lock(self.mcp_dir), ExitStack() as guards:
            config = self._read_settings()
            servers = config.get("servers", {})
            if name not in servers:
                raise KeyError(name)
            if expected is not _UNSPECIFIED and servers[name] != expected:
                raise ValueError("MCP settings changed; reload and try again")
            if isinstance(servers[name], dict) and servers[name].get("client_registration_ref"):
                raise ValueError("Remove the registered client before deleting the server")
            _guard_definition_change(guards, name, servers[name], None)
            del servers[name]
            self._write_settings(config)
        logger.info(f"MCP server '{name}' removed")

    def insert_server_if_absent(self, name: str, definition: Dict[str, Any]) -> None:
        """Save a setup template only if another writer has not added it."""
        with mcp_config_lock(self.mcp_dir):
            config = self._read_settings()
            servers = config.setdefault("servers", {})
            if name in servers:
                raise ValueError(f"MCP server '{name}' was added elsewhere; reload and try again")
            servers[name] = _protect_entry(definition)
            self._write_settings(config)

    def get_server_status(self, server_name: str, mcp_integration) -> Dict[str, Any]:
        """Get status of a specific MCP server.

        Args:
            server_name: Name of the server
            mcp_integration: MCPIntegration instance

        Returns:
            Status dictionary with keys:
            - found: bool - whether server exists in config
            - enabled: bool - whether server is enabled
            - connected: bool - whether server is connected
            - tool_count: int - number of available tools
            - error: str - error message if any
        """
        config = self.load_config()
        if not config:
            return {"found": False, "error": "No configuration found"}

        servers = config.get("servers", {})
        if server_name not in servers:
            return {"found": False, "error": f"Server '{server_name}' not found"}

        server_config = servers[server_name]
        enabled = server_config.get("enabled", False)

        # Check connection status via mcp_integration
        connected = False
        tool_count = 0

        if mcp_integration:
            connection = mcp_integration.server_connections.get(server_name)
            connected = connection is not None and connection.initialized

            # Count tools from this server
            for tool_info in mcp_integration.tool_registry.values():
                if tool_info.get("server") == server_name and tool_info.get("enabled", True):
                    tool_count += 1

        return {
            "found": True,
            "enabled": enabled,
            "connected": connected,
            "tool_count": tool_count,
            "transport": server_config.get("type", "stdio"),
            "error_code": (getattr(mcp_integration, "server_errors", None) or {}).get(server_name, ""),
        }

    def enable_server(self, server_name: str, *, expected: Any = _UNSPECIFIED) -> Dict[str, Any]:
        """Enable a specific MCP server.

        Args:
            server_name: Name of the server to enable

        Returns:
            Result dictionary with keys:
            - success: bool - whether operation succeeded
            - error: str - error message if failed
        """
        with mcp_config_lock(self.mcp_dir):
            config = self._read_settings()
            if not config:
                return {"success": False, "error": "No MCP configuration found"}
            servers = config.get("servers", {})
            if server_name not in servers:
                return {"success": False, "error": f"Server '{server_name}' not found"}
            if expected is not _UNSPECIFIED and servers[server_name] != expected:
                return {"success": False, "error": "MCP settings changed; reload and try again"}
            servers[server_name]["enabled"] = True
            self._write_settings(config)

        logger.info(f"MCP server '{server_name}' enabled")
        return {"success": True}

    def disable_server(self, server_name: str, *, expected: Any = _UNSPECIFIED) -> Dict[str, Any]:
        """Disable a specific MCP server.

        Args:
            server_name: Name of the server to disable

        Returns:
            Result dictionary with keys:
            - success: bool - whether operation succeeded
            - error: str - error message if failed
        """
        with mcp_config_lock(self.mcp_dir):
            config = self._read_settings()
            if not config:
                return {"success": False, "error": "No MCP configuration found"}
            servers = config.get("servers", {})
            if server_name not in servers:
                return {"success": False, "error": f"Server '{server_name}' not found"}
            if expected is not _UNSPECIFIED and servers[server_name] != expected:
                return {"success": False, "error": "MCP settings changed; reload and try again"}
            servers[server_name]["enabled"] = False
            self._write_settings(config)

        logger.info(f"MCP server '{server_name}' disabled")
        return {"success": True}

    def configure_server_keys(
        self,
        selected_servers: Dict[str, Dict],
        current_config: Dict,
        key_values: Dict[str, Dict[str, str]],
    ) -> Dict[str, Dict]:
        """Configure API keys for servers.

        This is the pure management logic - it takes key values
        and applies them to the server configuration.

        Args:
            selected_servers: Servers user selected
            current_config: Current configuration (for existing API keys)
            key_values: Dict of {server_name: {env_key: value}} with user-provided values

        Returns:
            Configured server dictionary
        """
        configured_servers = selected_servers.copy()

        for server_name, keys in key_values.items():
            if server_name in configured_servers:
                if "env" not in configured_servers[server_name]:
                    configured_servers[server_name]["env"] = {}

                # Apply user-provided keys
                for env_key, value in keys.items():
                    if value:  # Only set if user provided a value
                        configured_servers[server_name]["env"][env_key] = value

        return configured_servers

    def list_servers(self, mcp_integration) -> Dict[str, Any]:
        """List all MCP servers with their status.

        Args:
            mcp_integration: MCPIntegration instance

        Returns:
            Dictionary with keys:
            - servers: dict of {server_name: {enabled, connected, tool_count}}
            - total_servers: int
            - connected_servers: int
            - total_tools: int
        """
        config = self.load_config()
        servers = {}

        mcp_servers = mcp_integration.mcp_servers if mcp_integration else {}
        tool_registry = mcp_integration.tool_registry if mcp_integration else {}
        connections = mcp_integration.server_connections if mcp_integration else {}

        # Group tools by server
        server_tools: Dict[str, List[str]] = {}
        for tool_name, tool_info in tool_registry.items():
            if not tool_info.get("enabled", True):
                continue
            server_name = tool_info.get("server", "unknown")
            if server_name not in server_tools:
                server_tools[server_name] = []
            server_tools[server_name].append(tool_name)

        # List each configured server
        for server_name, server_config in mcp_servers.items():
            connection = connections.get(server_name)
            connected = connection is not None and connection.initialized
            tools = server_tools.get(server_name, [])

            servers[server_name] = {
                "enabled": server_config.get("enabled", False),
                "connected": connected,
                "tool_count": len(tools),
                "tools": tools,
            }

        # Also include servers from config that aren't in mcp_servers
        if config:
            for server_name, server_config in config.get("servers", {}).items():
                if server_name not in servers:
                    servers[server_name] = {
                        "enabled": server_config.get("enabled", False),
                        "connected": False,
                        "tool_count": 0,
                        "tools": [],
                    }

        total_servers = len(servers)
        connected_servers = sum(1 for s in servers.values() if s["connected"])
        total_tools = sum(s["tool_count"] for s in servers.values())

        return {
            "servers": servers,
            "total_servers": total_servers,
            "connected_servers": connected_servers,
            "total_tools": total_tools,
        }

    def list_tools(
        self, mcp_integration, server_filter: Optional[str] = None
    ) -> Dict[str, Any]:
        """List MCP tools.

        Args:
            mcp_integration: MCPIntegration instance
            server_filter: Optional server name to filter by

        Returns:
            Dictionary with keys:
            - tools: dict of {server_name: [{name, description}]}
            - total_tools: int
        """
        tool_registry = mcp_integration.tool_registry if mcp_integration else {}
        server_tools: Dict[str, List[Dict]] = {}

        for tool_name, tool_info in tool_registry.items():
            if not tool_info.get("enabled", True):
                continue
            server_name = tool_info.get("server", "unknown")
            if server_filter and server_name != server_filter:
                continue

            if server_name not in server_tools:
                server_tools[server_name] = []

            tool = {
                "name": tool_name,
                "description": tool_info.get("definition", {}).get("description", ""),
            }
            label = tool_info.get("display_name")
            if isinstance(label, str) and label and label != tool_name:
                tool["display_name"] = label
            server_tools[server_name].append(tool)

        total_tools = sum(len(tools) for tools in server_tools.values())

        return {
            "tools": server_tools,
            "total_tools": total_tools,
        }

    def get_servers_needing_keys(self, selected_servers: Dict[str, Dict]) -> List[str]:
        """Get list of servers that require API key configuration.

        Args:
            selected_servers: Servers user selected

        Returns:
            List of server names that need API keys
        """
        servers_needing_keys = []
        for name, config in selected_servers.items():
            if config.get("env"):
                servers_needing_keys.append(name)
        return servers_needing_keys

    def get_server_env_template(
        self, server_name: str, selected_servers: Dict[str, Dict]
    ) -> List[str]:
        """Get environment variable keys for a server.

        Args:
            server_name: Name of the server
            selected_servers: Selected server configurations

        Returns:
            List of environment variable keys
        """
        if server_name not in selected_servers:
            return []

        server_config = selected_servers[server_name]
        env_vars = server_config.get("env", {})
        return list(env_vars.keys())

    def get_existing_key_value(
        self, server_name: str, env_key: str, current_config: Dict
    ) -> Optional[str]:
        """Get existing API key value for a server.

        Args:
            server_name: Name of the server
            env_key: Environment variable key
            current_config: Current configuration

        Returns:
            Existing value or None
        """
        current_servers = current_config.get("servers", {})
        return current_servers.get(server_name, {}).get("env", {}).get(env_key, None)  # type: ignore[no-any-return]
