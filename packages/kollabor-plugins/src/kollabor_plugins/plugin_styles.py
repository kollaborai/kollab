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


def _outside_scope(selector: str, scope: re.Pattern[str]) -> bool:
    selector = re.sub(r"/\*.*?\*/", "", selector, flags=re.DOTALL)
    lowered = selector.lower()
    pieces = []
    cursor = 0
    while True:
        start = lowered.find(":not(", cursor)
        if start < 0:
            pieces.append(selector[cursor:])
            break
        pieces.append(selector[cursor:start])
        depth = 1
        index = start + len(":not(")
        quote: str | None = None
        escaped = False
        while index < len(selector) and depth:
            char = selector[index]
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
            index += 1
        cursor = index
    return not scope.search("".join(pieces))


def _find_unscoped(source: str, plugin_id: str, limit: int) -> list[str]:
    found: list[str] = []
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
            if at_name in {"media", "supports", "container", "layer", "document"}:
                found.extend(_find_unscoped(source[opening + 1:closing], plugin_id, limit - len(found)))
        else:
            scope = re.compile(
                r"\[\s*data-plugin\s*=\s*(?:\"" + re.escape(plugin_id)
                + r"\"|'" + re.escape(plugin_id) + r"'|" + re.escape(plugin_id) + r")\s*\]",
                re.IGNORECASE,
            )
            for selector in _selectors(prelude):
                if _outside_scope(selector, scope):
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
