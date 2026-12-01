"""Checks built plugin stylesheets for selectors outside their mount scope."""

import re
from pathlib import Path


def _next_open(source: str, start: int) -> int | None:
    quote: str | None = None
    escaped = False
    comment = False
    index = start
    while index < len(source):
        char = source[index]
        following = source[index + 1] if index + 1 < len(source) else ""
        if comment:
            if char == "*" and following == "/":
                comment = False
                index += 2
                continue
        elif quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
        elif char == "/" and following == "*":
            comment = True
            index += 2
            continue
        elif char in "\"'":
            quote = char
        elif char == "{":
            return index
        index += 1
    return None


def _block_end(source: str, start: int) -> int | None:
    depth = 1
    quote: str | None = None
    escaped = False
    comment = False
    index = start
    while index < len(source):
        char = source[index]
        following = source[index + 1] if index + 1 < len(source) else ""
        if comment:
            if char == "*" and following == "/":
                comment = False
                index += 2
                continue
        elif quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
        elif char == "/" and following == "*":
            comment = True
            index += 2
            continue
        elif char in "\"'":
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return None


def _selectors(prelude: str) -> list[str]:
    prelude = re.sub(r"/\*.*?\*/", "", prelude, flags=re.DOTALL)
    selectors = []
    start = 0
    depth = 0
    quote: str | None = None
    escaped = False
    for index, char in enumerate(prelude):
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
        elif char in "\"'":
            quote = char
        elif char in "([":
            depth += 1
        elif char in ")]":
            depth = max(0, depth - 1)
        elif char == "," and depth == 0:
            selector = prelude[start:index].strip()
            if selector:
                selectors.append(selector)
            start = index + 1
    selector = prelude[start:].strip()
    if selector:
        selectors.append(selector)
    return selectors


def _function_end(source: str, opening: int) -> int | None:
    depth = 1
    quote: str | None = None
    escaped = False
    index = opening + 1
    while index < len(source):
        char = source[index]
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
        elif char in "\"'":
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return None


def _outside_scope(selector: str, scope: re.Pattern[str]) -> bool:
    selector = re.sub(r"/\*.*?\*/", "", selector, flags=re.DOTALL)
    lowered = selector.lower()
    pieces = []
    cursor = 0
    while True:
        matches = [position for pseudo in (":not(", ":has(") if (position := lowered.find(pseudo, cursor)) >= 0]
        if not matches:
            pieces.append(selector[cursor:])
            break
        start = min(matches)
        pieces.append(selector[cursor:start])
        opening = lowered.find("(", start)
        closing = _function_end(selector, opening)
        if closing is None:
            pieces.append(selector[start:])
            break
        cursor = closing + 1
    selector = "".join(pieces)
    lowered = selector.lower()
    matches = [position for pseudo in (":is(", ":where(") if (position := lowered.find(pseudo)) >= 0]
    if matches:
        start = min(matches)
        opening = lowered.find("(", start)
        closing = _function_end(selector, opening)
        if closing is not None:
            alternatives = _selectors(selector[opening + 1:closing])
            return any(
                _outside_scope(selector[:start] + alternative + selector[closing + 1:], scope)
                for alternative in alternatives
            )
    return not scope.search(selector)


def _scope_root_is_plugin(prelude: str, scope: re.Pattern[str]) -> bool:
    start = prelude.lower().find("@scope") + len("@scope")
    remainder = prelude[start:].lstrip()
    if not remainder.startswith("("):
        return False
    closing = _function_end(remainder, 0)
    if closing is None:
        return False
    roots = _selectors(remainder[1:closing])
    return bool(roots) and all(not _outside_scope(root, scope) for root in roots)


def _find_unscoped(
    source: str,
    plugin_id: str,
    limit: int,
    *,
    within_plugin_scope: bool = False,
    scope: re.Pattern[str] | None = None,
) -> list[str]:
    found: list[str] = []
    if scope is None:
        scope = re.compile(
            r"\[\s*data-plugin\s*=\s*(?:\"" + re.escape(plugin_id)
            + r"\"|'" + re.escape(plugin_id) + r"'|" + re.escape(plugin_id) + r")\s*\]",
            re.IGNORECASE,
        )
    cursor = 0
    while cursor < len(source) and len(found) < limit:
        opening = _next_open(source, cursor)
        if opening is None:
            break
        closing = _block_end(source, opening + 1)
        if closing is None:
            break
        prelude = source[cursor:opening].strip()
        if prelude.startswith("@"):
            at_name = prelude[1:].split(None, 1)[0].split("(", 1)[0].lower()
            if at_name in {"media", "supports", "container", "layer", "document", "starting-style", "scope"}:
                nested_scope = within_plugin_scope or (
                    at_name == "scope" and _scope_root_is_plugin(prelude, scope)
                )
                found.extend(
                    _find_unscoped(
                        source[opening + 1:closing],
                        plugin_id,
                        limit - len(found),
                        within_plugin_scope=nested_scope,
                        scope=scope,
                    )
                )
        else:
            for selector in _selectors(prelude):
                if not within_plugin_scope and _outside_scope(selector, scope):
                    found.append(selector if len(selector) <= 160 else selector[:157] + "…")
                    if len(found) >= limit:
                        break
        cursor = closing + 1
    return found


def unscoped_css_selectors(root: Path, manifest: dict, *, limit: int = 5) -> list[str]:
    """Return up to ``limit`` selectors in the built stylesheet outside the plugin scope."""
    web = manifest.get("web")
    style = web.get("style") if isinstance(web, dict) else None
    plugin_id = manifest.get("id")
    if not isinstance(style, str) or not isinstance(plugin_id, str) or limit <= 0:
        return []
    root = Path(root).resolve()
    stylesheet = (root / style).resolve()
    dist = (root / "web" / "dist").resolve()
    if not stylesheet.is_relative_to(dist) or not stylesheet.is_file():
        return []
    try:
        source = stylesheet.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return []
    return _find_unscoped(source, plugin_id, limit)
