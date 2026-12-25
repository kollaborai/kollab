"""Resolve MCP wire aliases, canonical names and unambiguous raw names."""

import logging
from collections.abc import Collection
from typing import Any
from urllib.parse import quote

logger = logging.getLogger(__name__)


def make_canonical_mcp_name(server: str, raw: str) -> str:
    """Encode each component so separators inside names remain unambiguous."""
    return f"mcp:{quote(server, safe='')}:{quote(raw, safe='')}"


def canonical_mcp_name(alias: str, item: dict[str, Any]) -> str:
    server = str(item.get("server", ""))
    raw = str(item.get("remote_name") or alias)
    return str(item.get("canonical_name") or make_canonical_mcp_name(server, raw))


class MCPIdentityIndex:
    """Index identities once when processing a whole tool registry."""

    def __init__(self, registry: dict[str, dict[str, Any]], reserved_names: Collection[str] = ()):
        from .tool_registry import get_registry

        self.registry = registry
        self._reserved = set(reserved_names)
        for name in reserved_names:
            self._reserved.update((name.replace("_", "-"), name.replace("-", "_")))
        self._registry_unavailable = False
        try:
            for tool in get_registry().list():
                self._reserved.update((tool.name, tool.native_name, tool.xml_tag_name))
        except Exception:
            self._registry_unavailable = True
            logger.warning("MCP identity checks are unavailable")
        self._raw: dict[str, list[str]] = {}
        self._canonical: dict[str, list[str]] = {}
        self._qualified_alias: dict[str, list[str]] = {}
        for alias, item in registry.items():
            raw = str(item.get("remote_name") or alias)
            self._raw.setdefault(raw, []).append(alias)
            self._canonical.setdefault(canonical_mcp_name(alias, item), []).append(alias)
            qualified = make_canonical_mcp_name(str(item.get("server", "")), alias)
            self._qualified_alias.setdefault(qualified, []).append(alias)

    def is_reserved(self, name: str) -> bool:
        return self._registry_unavailable or name in self._reserved

    @property
    def available(self) -> bool:
        return not self._registry_unavailable

    def resolve(self, name: str) -> tuple[str | None, bool]:
        matches = set(self._raw.get(name, ()))
        matches.update(self._canonical.get(name, ()))
        matches.update(self._qualified_alias.get(name, ()))
        if name in self.registry:
            matches.add(name)
        if matches and self.is_reserved(name):
            return None, True
        if len(matches) == 1:
            return next(iter(matches)), False
        return None, len(matches) > 1

    def allows(self, scope: Collection[str], name: str) -> bool:
        alias, ambiguous = self.resolve(name)
        if ambiguous:
            return False
        if any(generic in scope for generic in ("mcp", "mcp-tool", "mcp_tool")):
            return True
        if alias is None:
            return name in scope
        item = self.registry[alias]
        server = str(item.get("server", ""))
        raw = str(item.get("remote_name") or alias)
        if alias in scope and self.resolve(alias) == (alias, False):
            return True
        for qualified in (canonical_mcp_name(alias, item), make_canonical_mcp_name(server, alias)):
            if qualified in scope and self.resolve(qualified) == (alias, False):
                return True
        return raw in scope and self.resolve(raw) == (alias, False)


def resolve_mcp_name(
    registry: dict[str, dict[str, Any]], name: str, reserved_names: Collection[str] = ()
) -> tuple[str | None, bool]:
    """Return the matching alias and whether an unqualified name is ambiguous."""
    return MCPIdentityIndex(registry, reserved_names).resolve(name)


def scope_allows_mcp_tool(
    scope: Collection[str], alias: str, registry: dict[str, dict[str, Any]], reserved_names: Collection[str] = ()
) -> bool:
    """Allow canonical and wire names, or a raw name only when unique."""
    return MCPIdentityIndex(registry, reserved_names).allows(scope, alias)
