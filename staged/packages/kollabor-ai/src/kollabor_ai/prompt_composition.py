"""Prompt libraries and role compositions for the System Prompts page.

A library is a folder of shared prompt sections under
~/.kollab/prompt-libraries/<library>/<key>.md. The "defaults" library is the
shipped _base section set: a file in its folder replaces that _base section
for every role. Any other library is the user's own, sections a role can add
(say, shorter versions for small local models).

A role (an agent bundle, or "default") picks from them in
~/.kollab/prompt-roles/<role>.json:

    {"variants": {
        "all":   {"exclude": ["notifications"], "add": ["local-lite/tool-workflow"]},
        "local": {"providers": ["ollama"], "exclude": ["code-review"], "add": []}}}

"exclude" drops _base sections by key, "add" appends library sections after
them in the order listed. A variant that lists the active profile's provider
wins over "all"; with no file, a role gets every _base section as before.
"""

import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from .prompt_overrides import (
    SAVED_HEADER_KEY,
    SHARED_HEADER_KEY,
    PromptOverrideError,
    PromptOverrideStore,
    defaults_section_key,
    is_shared_header_path,
    is_valid_bundle,
    is_valid_section_key,
)

logger = logging.getLogger(__name__)

DEFAULTS_LIBRARY = "defaults"
ALL_VARIANT = "all"

# Never excluded: the per-turn context and the base wrapper itself.
UNEXCLUDABLE_KEYS = frozenset({"01-session-context", "base_prompt"})

PROVIDER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
INCLUDE_RE = re.compile(r"""<trender\s+type=["']include["']\s+path=["']([^"']+)["']\s*/?>""", re.DOTALL)
FALLBACK_HEADER_MARKER = "\x00kollab-shared-header\x00"

_ENV_LIBRARIES_DIR = "KOLLAB_PROMPT_LIBRARIES_DIR"
_ENV_ROLES_DIR = "KOLLAB_PROMPT_ROLES_DIR"


class CompositionError(ValueError):
    """Invalid library, role or composition data."""


def get_libraries_dir() -> Path:
    env_dir = os.environ.get(_ENV_LIBRARIES_DIR)
    if env_dir:
        return Path(env_dir)
    return Path.home() / ".kollab" / "prompt-libraries"


def get_roles_dir() -> Path:
    env_dir = os.environ.get(_ENV_ROLES_DIR)
    if env_dir:
        return Path(env_dir)
    return Path.home() / ".kollab" / "prompt-roles"


class _LibraryStore(PromptOverrideStore):
    def _section_path(self, bundle: str, section_key: str) -> Path:
        if bundle == DEFAULTS_LIBRARY and section_key == SHARED_HEADER_KEY:
            section_key = SAVED_HEADER_KEY
        return super()._section_path(bundle, section_key)


def library_store() -> PromptOverrideStore:
    """Library sections share the override store's layout: <root>/<library>/<key>.md."""
    return _LibraryStore(root=get_libraries_dir())


def compose_base_wrapper(path: Path, content: str) -> str:
    """Add the shared header to preserved wrappers that predate the section."""
    if path.name != "base_prompt.md" or path.parent.name != "_base":
        return content
    section = Path("sections/shared-header.md")
    if not (path.parent / section).is_file():
        return content
    for match in INCLUDE_RE.finditer(content):
        included = path.parent / match.group(1).strip()
        if is_shared_header_path(included) and included.is_file():
            return content
    return (
        f'{content.rstrip()}\n{FALLBACK_HEADER_MARKER}'
        f'<trender type="include" path="{section.as_posix()}" />\n'
    )


def is_base_section(path: Any) -> bool:
    """True for a section file in an agents _base/sections folder.

    base_prompt.md and the packs beside it only list includes. They are never a section: leaving one out of a role
    would drop everything it includes.
    """
    try:
        parts = Path(path).parts
    except TypeError:
        return False
    return ("_base", "sections") in zip(parts, parts[1:])


def resolve_include(file_path: str, base_path: Path, project_path: Optional[Path] = None) -> Optional[Path]:
    """The file an include names, or None for a shared _base file no agent tier has.

    A copied agent keeps includes such as ../_base/base_prompt.md, but its own tier may not have a sibling _base
    directory. In that case, resolve shared base files by agent tier so user overrides win and bundled files continue
    to receive releases.
    """
    include = Path(file_path)
    path = (Path(base_path) / include).resolve()
    if include.is_absolute() or include.parts[:2] != ("..", "_base"):
        return path
    # A symlink can make the direct relative path appear to exist while resolving outside every agent tier. Shared
    # base includes are only valid when their final target remains in the tier that owns them.
    try:
        from kollabor_config.config_utils import get_agent_tier_dirs

        agent = Path(base_path).resolve()
        tiers = [Path(tier).resolve() for tier in get_agent_tier_dirs(project_path)]
        own_tier = next((tier for tier in tiers if agent.is_relative_to(tier)), agent.parent)
        if path.is_relative_to(own_tier) and path.is_file():
            return path
        for tier in tiers:
            candidate = tier.joinpath(*include.parts[1:]).resolve()
            if candidate.is_relative_to(tier) and candidate.is_file():
                return candidate
    except Exception as exc:
        logger.debug(f"Could not resolve shared agent include {file_path}: {exc}")
    return None


def list_user_libraries() -> List[str]:
    """User library names (every library folder except defaults), sorted."""
    root = get_libraries_dir()
    if not root.is_dir():
        return []
    return sorted(
        entry.name
        for entry in root.iterdir()
        if entry.is_dir()
        and entry.name != DEFAULTS_LIBRARY
        and is_valid_bundle(entry.name)
    )


def _below(root: Path, name: str, suffix: str = "") -> Path:
    """``<root>/<name><suffix>``, held below ``root`` (#980).

    The name is already a plain name (``is_valid_bundle``: letters, digits, ``_`` and ``-``); this keeps the joined
    path below the root as a second check. It is a lexical check on purpose: a role file may be a symlink into a
    dotfiles folder, and only the name decides where under the root a file goes.
    """
    base = os.path.join(os.path.abspath(root), "")
    path = os.path.abspath(os.path.join(base, name + suffix))
    if not path.startswith(base):
        raise CompositionError(f"invalid name: {name!r}")
    return Path(path)


def create_library(name: str) -> Path:
    if not is_valid_bundle(name) or name == DEFAULTS_LIBRARY:
        raise CompositionError(f"invalid library name: {name!r}")
    path = _below(get_libraries_dir(), name)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _clean_variant(name: str, raw: Any) -> Dict[str, Any]:
    if not isinstance(raw, dict):
        raise CompositionError(f"variant {name!r} must be an object")
    exclude = raw.get("exclude", [])
    add = raw.get("add", [])
    providers = raw.get("providers", [])
    if not isinstance(exclude, list) or not all(
        is_valid_section_key(k) for k in exclude
    ):
        raise CompositionError(f"variant {name!r}: exclude must be section keys")
    if any(k in UNEXCLUDABLE_KEYS for k in exclude):
        raise CompositionError(f"variant {name!r}: that section is always sent")
    if not isinstance(add, list):
        raise CompositionError(f"variant {name!r}: add must be a list")
    for ref in add:
        lib, _, key = str(ref).partition("/")
        if (
            not is_valid_bundle(lib)
            or lib == DEFAULTS_LIBRARY
            or not is_valid_section_key(key)
        ):
            raise CompositionError(f"variant {name!r}: bad library section {ref!r}")
    if not isinstance(providers, list) or not all(
        isinstance(p, str) and PROVIDER_RE.match(p) for p in providers
    ):
        raise CompositionError(f"variant {name!r}: providers must be provider names")
    cleaned: Dict[str, Any] = {
        "exclude": list(dict.fromkeys(defaults_section_key(key) for key in exclude)),
        "add": list(dict.fromkeys(add)),
    }
    if name != ALL_VARIANT:
        cleaned["providers"] = list(dict.fromkeys(providers))
    return cleaned


def clean_composition(data: Any) -> Dict[str, Any]:
    """Validated copy of a composition; raises CompositionError."""
    if not isinstance(data, dict) or not isinstance(data.get("variants"), dict):
        raise CompositionError('composition must be {"variants": {...}}')
    variants: Dict[str, Any] = {}
    for name, raw in data["variants"].items():
        if not is_valid_bundle(name):
            raise CompositionError(f"invalid variant name: {name!r}")
        variants[name] = _clean_variant(name, raw)
    variants.setdefault(ALL_VARIANT, {"exclude": [], "add": []})
    return {"variants": variants}


def _role_path(role: str) -> Path:
    if not is_valid_bundle(role):
        raise CompositionError(f"invalid role name: {role!r}")
    return _below(get_roles_dir(), role, ".json")


def load_composition(role: str) -> Dict[str, Any]:
    """The role's composition; every _base section when it has none."""
    empty = {"variants": {ALL_VARIANT: {"exclude": [], "add": []}}}
    try:
        path = _role_path(role)
    except CompositionError:
        return empty
    try:
        return clean_composition(json.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return empty
    except (OSError, ValueError) as exc:
        logger.warning(f"Ignoring unreadable prompt composition {path}: {exc}")
        return empty


def save_composition(role: str, data: Any) -> Dict[str, Any]:
    cleaned = clean_composition(data)
    path = _role_path(role)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cleaned, indent=2) + "\n", encoding="utf-8")
    logger.info(f"Saved prompt composition for {role}")
    return cleaned


def active_variant_name(composition: Dict[str, Any], provider: Optional[str]) -> str:
    if provider:
        for name, variant in composition["variants"].items():
            if name != ALL_VARIANT and provider in variant.get("providers", []):
                return name
    return ALL_VARIANT


def active_variant(
    role: str, provider: Optional[str], variant: Optional[str] = None
) -> Dict[str, Any]:
    """The variant a render uses: the one named, else the provider's, else "all"."""
    composition = load_composition(role)
    if variant in composition["variants"]:
        return composition["variants"][variant]
    return composition["variants"][active_variant_name(composition, provider)]


def library_section(ref: str) -> Optional[str]:
    """Text of a "library/key" section, or None when it is missing."""
    lib, _, key = ref.partition("/")
    try:
        return library_store().get_override(lib, key)
    except PromptOverrideError:
        return None


def added_sections_text(
    role: str, provider: Optional[str], variant: Optional[str] = None
) -> str:
    """The role's added library sections, joined in order; missing ones skipped."""
    parts = []
    for ref in active_variant(role, provider, variant).get("add", []):
        text = library_section(ref)
        if text is None:
            logger.warning(f"Prompt role {role} adds missing library section {ref}")
            continue
        parts.append(text.strip())
    return "\n\n".join(part for part in parts if part)
