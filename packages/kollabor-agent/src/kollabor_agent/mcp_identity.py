"""Resolve MCP wire aliases, canonical names and unambiguous raw names."""

from collections.abc import Collection
from typing import Any


def canonical_mcp_name(alias: str, item: dict[str, Any]) -> str:
    server = str(item.get("server", ""))
    raw = str(item.get("remote_name") or alias)
    return str(item.get("canonical_name") or f"mcp:{server}:{raw}")


class MCPIdentityIndex:
    """Index identities once when processing a whole tool registry."""

    def __init__(self, registry: dict[str, dict[str, Any]]):
        self.registry = registry
        self._raw: dict[str, list[str]] = {}
        self._canonical: dict[str, list[str]] = {}
        for alias, item in registry.items():
            raw = str(item.get("remote_name") or alias)
            self._raw.setdefault(raw, []).append(alias)
            self._canonical.setdefault(canonical_mcp_name(alias, item), []).append(alias)

    def resolve(self, name: str) -> tuple[str | None, bool]:
        if name in self.registry:
            if any(alias != name for alias in self._raw.get(name, ())):
                return None, True
            return name, False
        canonical = self._canonical.get(name, ())
        if len(canonical) == 1:
            return canonical[0], False
        raw = self._raw.get(name, ())
        if len(raw) == 1:
            return raw[0], False
        return None, len(canonical) > 1 or len(raw) > 1

    def allows(self, scope: Collection[str], name: str) -> bool:
        if any(generic in scope for generic in ("mcp", "mcp-tool", "mcp_tool")):
            return True
        alias, ambiguous = self.resolve(name)
        if ambiguous:
            return False
        if alias is None:
            return name in scope
        item = self.registry[alias]
        server = str(item.get("server", ""))
        raw = str(item.get("remote_name") or alias)
        if alias in scope or canonical_mcp_name(alias, item) in scope or f"mcp:{server}:{alias}" in scope:
            return True
        return raw in scope and len(self._raw.get(raw, ())) == 1


def resolve_mcp_name(registry: dict[str, dict[str, Any]], name: str) -> tuple[str | None, bool]:
    """Return the matching alias and whether an unqualified name is ambiguous."""
    return MCPIdentityIndex(registry).resolve(name)


def scope_allows_mcp_tool(scope: Collection[str], alias: str, registry: dict[str, dict[str, Any]]) -> bool:
    """Allow canonical and wire names, or a raw name only when unique."""
    return MCPIdentityIndex(registry).allows(scope, alias)
