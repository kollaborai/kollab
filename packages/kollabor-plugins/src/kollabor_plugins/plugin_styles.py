"""Conservative containment checks for built plugin stylesheets."""

from pathlib import Path

import tinycss2


def _selectors(tokens: list) -> list[list]:
    """Split only on selector-list commas, never commas inside functions or strings."""
    selectors: list[list] = [[]]
    for token in tokens:
        if token.type == "comment":
            continue
        if token.type == "literal" and token.value == ",":
            selectors.append([])
        else:
            selectors[-1].append(token)
    return selectors


def _plugin_attribute(token, plugin_id: str) -> bool:
    if token.type != "[] block":
        return False
    parts = [part for part in token.content if part.type not in {"whitespace", "comment"}]
    return (
        len(parts) == 3
        and parts[0].type == "ident"
        and parts[0].lower_value == "data-plugin"
        and parts[1].type == "literal"
        and parts[1].value == "="
        and parts[2].type in {"ident", "string"}
        and parts[2].value == plugin_id
    )


def _contains_nesting(tokens: list) -> bool:
    for token in tokens:
        if token.type == "literal" and token.value == "&":
            return True
        if token.type == "function" and _contains_nesting(token.arguments):
            return True
        if token.type in {"[] block", "() block", "{} block"} and _contains_nesting(token.content):
            return True
    return False


def _is_scoped(tokens: list, plugin_id: str, *, parent_scoped: bool = False) -> bool:
    """Prove a narrow grammar; unfamiliar selectors get a warning, never a free pass.

    An exact leading mount attribute anchors the selector. Only descendant and
    child combinators preserve that proof. A nested rule may use an implicit
    descendant or a leading &, but an & hidden in a function is not proof.
    Functions after a proven anchor only further constrain its compound.
    """
    parts = [token for token in tokens if token.type not in {"whitespace", "comment"}]
    if not parts:
        return False
    anchored = _plugin_attribute(parts[0], plugin_id)
    if parent_scoped:
        anchored = anchored or (parts[0].type == "literal" and parts[0].value == "&")
        anchored = anchored or not _contains_nesting(parts)
    if not anchored:
        return False
    return all(
        token.type in {"ident", "hash", "[] block", "function"}
        or (token.type == "literal" and token.value in {"*", ".", ":", ">", "&"})
        for token in parts
    )


def _scope_root_is_plugin(tokens: list, plugin_id: str) -> bool:
    parts = [token for token in tokens if token.type not in {"whitespace", "comment"}]
    return bool(parts) and parts[0].type == "() block" and all(
        _is_scoped(root, plugin_id) for root in _selectors(parts[0].content)
    )


def _find_unscoped(rules: list, plugin_id: str, limit: int) -> list[str]:
    found: list[str] = []

    def warn(description: str) -> None:
        found.append(description if len(description) <= 160 else description[:157] + "…")

    def walk(items: list, *, within_scope: bool = False, parent_scoped: bool = False) -> None:
        for rule in items:
            if len(found) >= limit:
                return
            if rule.type == "error":
                warn(f"Unparsed CSS at line {rule.source_line}")
            elif rule.type == "at-rule":
                # Frame labels are not element selectors. Every other block is
                # traversed, including unknown/future grouping rules.
                if rule.lower_at_keyword in {"keyframes", "-webkit-keyframes"}:
                    continue
                if rule.lower_at_keyword == "import":
                    warn("@import (stylesheet scope not checked)")
                if rule.content is not None:
                    scoped = within_scope or (
                        rule.lower_at_keyword == "scope" and _scope_root_is_plugin(rule.prelude, plugin_id)
                    )
                    walk(
                        tinycss2.parse_blocks_contents(rule.content, skip_comments=True, skip_whitespace=True),
                        within_scope=scoped,
                        parent_scoped=parent_scoped,
                    )
            elif rule.type == "qualified-rule":
                selectors = _selectors(rule.prelude)
                scoped = [_is_scoped(selector, plugin_id, parent_scoped=parent_scoped) for selector in selectors]
                for selector, safe in zip(selectors, scoped, strict=True):
                    if not within_scope and not safe:
                        warn(tinycss2.serialize(selector).strip() or "Empty CSS selector")
                        if len(found) >= limit:
                            return
                walk(
                    tinycss2.parse_blocks_contents(rule.content, skip_comments=True, skip_whitespace=True),
                    within_scope=within_scope,
                    parent_scoped=all(scoped),
                )

    walk(rules)
    return found


def unscoped_css_selectors(root: Path, manifest: dict, *, limit: int = 5) -> list[str]:
    """Return selectors without a containment proof, or diagnostics for uncheckable CSS.

    This is an install-review hint, not CSS isolation or a browser equivalence
    checker. Complex but safe selectors may warn; stylesheets are never rewritten.
    """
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
        source = stylesheet.read_bytes()
    except OSError:
        return ["Stylesheet could not be read"]
    try:
        rules, _encoding = tinycss2.parse_stylesheet_bytes(source, skip_comments=True, skip_whitespace=True)
        return _find_unscoped(rules, plugin_id, limit)
    except RecursionError:
        return ["Stylesheet nesting could not be checked"]
