"""System Prompts page routes: list, inspect, override, preview.

Overrides live in the user space (see kollabor_ai.prompt_overrides) and
are honored by the real prompt path — PromptRenderer consults the store
when it resolves section includes, so a PUT here changes what agents
receive on their next prompt build. Bundled files are never modified.
"""

import asyncio
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, HTTPException  # type: ignore[import-not-found]

from kollabor_agent.agent_manager import default_display_name
from kollabor_ai.prompt_composition import (
    ALL_VARIANT,
    DEFAULTS_LIBRARY,
    CompositionError,
    create_library,
    is_base_section,
    library_store,
    list_user_libraries,
    load_composition,
    save_composition,
)
from kollabor_ai.prompt_overrides import (
    DEFAULT_BUNDLE,
    PromptOverrideError,
    PromptOverrideStore,
    defaults_section_key,
)
from kollabor_ai.prompt_sections import (
    PromptSectionWalker,
    SectionInfoError,
    count_tokens,
)

router = APIRouter(prefix="/prompts", tags=["prompts"])

_walker: Optional[PromptSectionWalker] = None
_store: PromptOverrideStore = PromptOverrideStore()


def get_walker() -> PromptSectionWalker:
    """Walker used by the routes (tests may swap it via set_walker).

    Unless one was set, each request gets a new one over a fresh AgentManager, the
    resolver POST /sessions and GET /agents/bundles use: a bundle resolves local,
    then global, then bundled, and an agent made since the last request shows up.
    """
    if _walker is not None:
        return _walker
    from kollabor_agent.agent_manager import AgentManager

    return PromptSectionWalker(store=get_store(), agent_manager=AgentManager())


def get_store() -> PromptOverrideStore:
    """Store used by the routes (tests may swap it via set_store)."""
    return _store


def set_walker(walker: Optional[PromptSectionWalker]) -> None:
    global _walker
    _walker = walker


def set_store(store: PromptOverrideStore) -> None:
    global _store
    _store = store


def _resolve_bundle(bundle: str, walker: PromptSectionWalker) -> Any:
    """AgentRuntime for an agent bundle, or None for the default bundle."""
    if bundle == DEFAULT_BUNDLE:
        return None
    try:
        agent = walker.agent_manager.get_agent(bundle)
    except Exception:
        agent = None
    if agent is None:
        raise HTTPException(status_code=404, detail=f"unknown prompt bundle: {bundle}")
    return agent


@router.get("")
async def list_prompts() -> Dict[str, Any]:
    """All prompt bundles: every agent bundle plus the default file prompt."""
    bundles: list = []
    default_agent = None
    try:
        for agent in get_walker().agent_manager.list_agents():
            name = str(getattr(agent, "name", "") or "")
            if name == DEFAULT_BUNDLE:
                default_agent = agent  # the default row below is it
                continue
            if not name:
                continue
            bundles.append(
                {
                    "bundle": name,
                    "description": str(getattr(agent, "description", "") or ""),
                    "display_name": str(getattr(agent, "display_name", "") or default_display_name(name)),
                    "division": str(getattr(agent, "division", "") or ""),
                    "source": str(getattr(agent, "source", "") or "bundled"),
                    "default": False,
                }
            )
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail=f"could not list agent bundles: {exc}"
        )
    bundles.append(
        {
            "bundle": DEFAULT_BUNDLE,
            "description": "Default file-based system prompt (agents/default)",
            "display_name": str(getattr(default_agent, "display_name", "") or default_display_name(DEFAULT_BUNDLE)),
            "division": str(getattr(default_agent, "division", "") or ""),
            "source": "bundled",
            "default": True,
        }
    )
    bundles.sort(key=lambda item: (not item["default"], item["bundle"]))
    return {"bundles": bundles, "count": len(bundles)}


@router.get("/{bundle}/sections")
async def list_sections(bundle: str) -> Dict[str, Any]:
    """Sections of a bundle's prompt in true assembly order."""
    return describe_sections(bundle, get_walker())


def describe_sections(bundle: str, walker: PromptSectionWalker) -> Dict[str, Any]:
    _resolve_bundle(bundle, walker)
    try:
        sections = walker.walk(bundle)
    except SectionInfoError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return {
        "bundle": bundle,
        "sections": [section.as_dict() for section in sections],
        "count": len(sections),
    }


@router.get("/{bundle}/sections/{key}")
async def get_section(bundle: str, key: str) -> Dict[str, Any]:
    """Raw content of one section (override if present, else bundled)."""
    return read_section(bundle, key, get_walker())


def read_section(bundle: str, key: str, walker: PromptSectionWalker) -> Dict[str, Any]:
    _resolve_bundle(bundle, walker)
    try:
        data = walker.section_content(bundle, key)
    except SectionInfoError as exc:
        status = 404
        raise HTTPException(status_code=status, detail=str(exc))
    overridden = get_store().has_override(bundle, key)
    return {
        "bundle": bundle,
        "key": key,
        "overridden": overridden,
        "source": "override" if overridden else data["source"],
        "content": data["content"],
        "tokens": count_tokens(data["content"]),
    }


@router.put("/{bundle}/sections/{key}")
async def put_override(
    bundle: str,
    key: str,
    body: Dict[str, Any] = Body(...),
) -> Dict[str, Any]:
    """Save a user override for an editable section. 4xx for others."""
    walker = get_walker()
    _resolve_bundle(bundle, walker)
    content = body.get("content")
    if not isinstance(content, str):
        raise HTTPException(
            status_code=422, detail='body must be {"content": "..."} (string)'
        )
    try:
        sections = {s.key: s for s in walker.walk(bundle)}
    except SectionInfoError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    section = sections.get(key)
    if section is None:
        raise HTTPException(status_code=404, detail=f"unknown section key: {key}")
    if section.kind != "editable":
        raise HTTPException(
            status_code=400,
            detail=f"section {key} is {section.kind}, not editable; "
            "only editable section files can be overridden",
        )
    try:
        path = get_store().save_override(bundle, key, content)
    except PromptOverrideError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return {
        "bundle": bundle,
        "key": key,
        "overridden": True,
        "path": str(path),
        "tokens": count_tokens(content),
    }


@router.delete("/{bundle}/sections/{key}")
async def delete_override(bundle: str, key: str) -> Dict[str, Any]:
    """Remove a user override; the bundled content applies again."""
    _resolve_bundle(bundle, get_walker())
    deleted = get_store().delete_override(bundle, key)
    if not deleted:
        raise HTTPException(
            status_code=404, detail=f"no override exists for {bundle}/{key}"
        )
    return {"bundle": bundle, "key": key, "overridden": False}


@router.get("/{bundle}/preview")
async def preview_prompt(bundle: str, variant: Optional[str] = None) -> Dict[str, Any]:
    """Rendered prompt with overrides applied (what the agent would get).

    ``variant`` renders one of the role's composition variants; without it the
    preview is the All Models variant (the engine has no active provider).
    """
    walker = get_walker()
    agent = _resolve_bundle(bundle, walker)
    try:
        from kollabor_ai.prompt_renderer import render_system_prompt

        if agent is not None:
            text, base_dir = walker.base_prompt_info(bundle)
        else:
            from kollabor_config.config_utils import (
                get_system_prompt_content,
                get_system_prompt_path,
            )

            text = get_system_prompt_content()
            base_dir = get_system_prompt_path().parent
        rendered = await asyncio.to_thread(
            render_system_prompt,
            text,
            base_path=base_dir,
            agent_manager=walker.agent_manager,
            prompt_bundle=bundle,
            override_store=get_store(),
            variant=variant,
        )
    except SectionInfoError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"prompt preview failed: {exc}")
    return {"bundle": bundle, "tokens": count_tokens(rendered), "prompt": rendered}


# --- Libraries and role compositions -------------------------------------
#
# The page's Libraries list shared sections ("defaults" is the shipped _base
# set; others are the user's own) and its Roles pick from them. See
# kollabor_ai.prompt_composition for the files and how a render uses them.


def _role_names(walker: PromptSectionWalker) -> list:
    names = [DEFAULT_BUNDLE]
    try:
        for agent in walker.agent_manager.list_agents():
            name = str(getattr(agent, "name", "") or "")
            if name and name != DEFAULT_BUNDLE:
                names.append(name)
    except Exception:
        pass
    return sorted(set(names), key=lambda n: (n != DEFAULT_BUNDLE, n))


def _defaults_sections(walker: PromptSectionWalker) -> list:
    """The _base sections, in the order the default prompt assembles them."""
    try:
        sections = walker.walk(DEFAULT_BUNDLE)
    except SectionInfoError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    # base_prompt.md only lists includes: its sections are the rows, not it.
    return [
        s
        for s in sections
        if s.source_path and is_base_section(s.source_path) and s.key != "base_prompt"
    ]


def _uses(role: str, ref: str, library: str) -> bool:
    """Does the role's All Models variant send this section?"""
    variant = load_composition(role)["variants"][ALL_VARIANT]
    if library == DEFAULTS_LIBRARY:
        return ref not in variant["exclude"]
    return f"{library}/{ref}" in variant["add"]


@router.get("/libraries")
async def list_libraries() -> Dict[str, Any]:
    """Every library with its sections, and how many roles send each one."""
    walker = get_walker()
    roles = _role_names(walker)
    libs = library_store()
    role_sections = {
        role: {s.key for s in walker.walk(role) if s.source_path and is_base_section(s.source_path)}
        for role in roles
    }

    def used_by(library: str, key: str) -> int:
        return sum(
            1 for role in roles
            if (library != DEFAULTS_LIBRARY or key in role_sections[role])
            and _uses(role, key, library)
        )

    defaults = []
    for s in _defaults_sections(walker):
        edited = libs.get_override(DEFAULTS_LIBRARY, s.key)
        defaults.append(
            {
                **s.as_dict(),
                "edited": edited is not None,
                "tokens": count_tokens(edited) if edited is not None else s.tokens,
                "used_by": used_by(DEFAULTS_LIBRARY, s.key),
            }
        )
    libraries = [{"name": DEFAULTS_LIBRARY, "builtin": True, "sections": defaults}]
    for name in list_user_libraries():
        rows = []
        for item in libs.list_overrides(name):
            content = libs.get_override(name, item["section_key"]) or ""
            rows.append(
                {
                    "key": item["section_key"],
                    "title": _title(content, item["section_key"]),
                    "kind": "editable",
                    "source_path": item["path"],
                    "tokens": count_tokens(content),
                    "edited": False,
                    "used_by": used_by(name, item["section_key"]),
                }
            )
        libraries.append({"name": name, "builtin": False, "sections": rows})
    return {"libraries": libraries, "roles": roles}


def _title(content: str, key: str) -> str:
    from kollabor_ai.prompt_sections import _section_title

    return _section_title(content, key)


@router.post("/libraries")
async def create_user_library(body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    name = body.get("name")
    try:
        path = create_library(name if isinstance(name, str) else "")
    except CompositionError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return {"name": name, "path": str(path)}


def _defaults_section(walker: PromptSectionWalker, key: str) -> Any:
    key = defaults_section_key(key)
    for section in _defaults_sections(walker):
        if section.key == key:
            return section
    raise HTTPException(status_code=404, detail=f"unknown defaults section: {key}")


@router.get("/libraries/{library}/sections/{key}")
async def get_library_section(library: str, key: str) -> Dict[str, Any]:
    libs = library_store()
    content = libs.get_override(library, key)
    edited = content is not None
    if library == DEFAULTS_LIBRARY and content is None:
        section = _defaults_section(get_walker(), key)
        try:
            content = await asyncio.to_thread(
                Path(section.source_path).read_text, encoding="utf-8"
            )
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"cannot read {key}: {exc}")
    if content is None:
        raise HTTPException(status_code=404, detail=f"no section {library}/{key}")
    return {
        "library": library,
        "key": key,
        "edited": edited and library == DEFAULTS_LIBRARY,
        "content": content,
        "tokens": count_tokens(content),
    }


@router.put("/libraries/{library}/sections/{key}")
async def put_library_section(
    library: str, key: str, body: Dict[str, Any] = Body(...)
) -> Dict[str, Any]:
    """Save a section: a defaults edit reaches every role; a user library gains one."""
    content = body.get("content")
    if not isinstance(content, str):
        raise HTTPException(
            status_code=422, detail='body must be {"content": "..."} (string)'
        )
    if library == DEFAULTS_LIBRARY:
        section = _defaults_section(get_walker(), key)
        if section.kind != "editable":
            raise HTTPException(
                status_code=400, detail=f"section {key} is {section.kind}, not editable"
            )
    elif library not in list_user_libraries():
        raise HTTPException(status_code=404, detail=f"unknown library: {library}")
    try:
        path = library_store().save_override(library, key, content)
    except PromptOverrideError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return {"library": library, "key": key, "path": str(path), "tokens": count_tokens(content)}


@router.delete("/libraries/{library}/sections/{key}")
async def delete_library_section(library: str, key: str) -> Dict[str, Any]:
    """Defaults: back to the shipped text. A user library: the section is gone."""
    if not library_store().delete_override(library, key):
        raise HTTPException(status_code=404, detail=f"nothing saved for {library}/{key}")
    return {"library": library, "key": key, "deleted": True}


@router.get("/{bundle}/composition")
async def get_composition(bundle: str) -> Dict[str, Any]:
    _resolve_bundle(bundle, get_walker())
    return {"bundle": bundle, **load_composition(bundle)}


@router.put("/{bundle}/composition")
async def put_composition(bundle: str, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """Replace the role's picks: {"variants": {"all": {"exclude": [], "add": []}, ...}}."""
    _resolve_bundle(bundle, get_walker())
    try:
        saved = save_composition(bundle, body)
    except CompositionError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return {"bundle": bundle, **saved}
