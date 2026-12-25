"""Existing HTTP settings resources exposed over the bounded device channel."""

from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import httpx
from fastapi import FastAPI, HTTPException
from starlette.routing import Match

# Exact router templates. An engine route added elsewhere remains local until
# its data, authorization, persistence and side effects are accounted for here.
_RESOURCES = {
    "/prompts": {"GET"},
    "/prompts/{bundle}/sections": {"GET"},
    "/prompts/{bundle}/sections/{key}": {"GET", "PUT", "DELETE"},
    "/prompts/{bundle}/preview": {"GET"},
    "/prompts/libraries": {"GET", "POST"},
    "/prompts/libraries/{library}/sections/{key}": {"GET", "PUT", "DELETE"},
    "/prompts/{bundle}/composition": {"GET", "PUT"},
    "/profiles": {"GET", "POST"},
    "/profiles/choices": {"GET"},
    "/profiles/{name}": {"GET", "PUT", "DELETE"},
    "/loadouts": {"GET", "POST"},
    "/loadouts/{name}": {"PUT", "DELETE"},
    "/jobs": {"GET", "PUT"},
    "/hub/cron-jobs": {"GET"},
    "/hub/schedules": {"GET", "POST"},
    "/hub/schedules/{schedule_id}": {"PUT", "DELETE"},
    "/plugins": {"GET"},
    "/plugins/{plugin_id}/settings": {"GET", "PUT"},
    "/plugins/{plugin_id}/enable": {"POST"},
    "/plugins/{plugin_id}/disable": {"POST"},
    "/mcp/servers": {"GET"},
}
_PROFILE_PREFERENCES = {
    "name", "new_name", "provider", "model", "description", "temperature",
    "max_tokens", "effort", "hidden_models", "context_window", "compaction_threshold_k",
}


@lru_cache(maxsize=1)
def _application() -> FastAPI:
    from .routes import hub, loadouts, mcp, plugins, profiles, prompts

    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
    app.state.plugin_events = plugins.PluginEventHub()
    app.state.plugin_dispatcher = plugins.PluginDispatcher(app.state.plugin_events, plugins.PluginTokenStore())
    for router in (hub.router, loadouts.router, mcp.router, plugins.router, profiles.router, prompts.router):
        app.router.routes.extend(route for route in router.routes if route.path in _RESOURCES)
    return app


def _route(app: FastAPI, method: str, path: str):
    for candidate in app.routes:
        match, params = candidate.matches({"type": "http", "method": method, "path": path})
        if match == Match.FULL and method in _RESOURCES[candidate.path]:
            return candidate, params["path_params"]
    raise HTTPException(403, "Open this setting on the target device to continue")


async def call_device_resource(data: dict, *, workspace: str, writable: bool) -> dict:
    method, resource = data.get("method"), data.get("resource")
    if method not in ("GET", "POST", "PUT", "DELETE") or not isinstance(resource, str) or len(resource) > 4096:
        raise HTTPException(400, "Invalid device settings resource")
    if method != "GET" and not writable:
        raise HTTPException(403, "Remote settings editing is disabled on this device")
    try:
        url = urlsplit(resource)
    except ValueError:
        raise HTTPException(400, "Invalid device settings resource") from None
    path = unquote(url.path)
    if (
        not path.startswith("/") or url.scheme or url.netloc or url.fragment
        or any(part in ("", ".", "..") for part in path[1:].split("/"))
        or any(char in path for char in ("\\", "\x00", "%"))
    ):
        raise HTTPException(400, "Invalid device settings resource")

    app = _application()
    route, params = _route(app, method, path)
    body = data.get("body")
    if route.path.startswith("/prompts") and method == "PUT":
        from .agent_settings_operations import allow_prompt_templates

        previous = ""
        if route.path == "/prompts/{bundle}/sections/{key}":
            from .routes.prompts import read_section

            previous = read_section(params["bundle"], params["key"], _remote_prompt_walker(workspace))["content"]
        elif route.path == "/prompts/libraries/{library}/sections/{key}":
            from .routes.prompts import get_library_section

            previous = (await get_library_section(params["library"], params["key"]))["content"]
        allow_prompt_templates(body, previous=previous)
    try:
        query = parse_qs(url.query, keep_blank_values=True, max_num_fields=20)
    except ValueError:
        raise HTTPException(400, "Invalid settings query") from None
    if "workspace" in query:
        query["workspace"] = [workspace]
    if route.path.startswith("/profiles") and method in {"POST", "PUT"}:
        if not isinstance(body, dict) or body.keys() - _PROFILE_PREFERENCES:
            raise HTTPException(403, "Connection and credential settings must be changed on the target device")
        if method == "PUT" and "provider" in body:
            from .routes.profiles import _get_profile_manager

            profile = _get_profile_manager().get_profile(params["name"])
            if profile is None or profile.provider != body["provider"]:
                raise HTTPException(403, "Change the profile's connection on the target device")
    if method == "GET" and route.path in {
        "/prompts/{bundle}/preview", "/prompts/{bundle}/sections", "/prompts/{bundle}/sections/{key}",
    }:
        from .routes.prompts import describe_sections, read_section

        walker = _remote_prompt_walker(workspace)
        bundle = params["bundle"]
        if route.path.endswith("/preview"):
            return _stored_prompt_preview(bundle, query.get("variant", [None])[0], walker)
        if "key" in params:
            return read_section(bundle, params["key"], walker)
        return describe_sections(bundle, walker)
    if route.path in {"/plugins/{plugin_id}/enable", "/plugins/{plugin_id}/disable"}:
        if query.get("kind") != ["built-in"]:
            raise HTTPException(403, "Manage installed plugin processes on the target device")
    if route.path == "/plugins/{plugin_id}/settings":
        return _plugin_settings(params["plugin_id"], query.get("kind", [None])[0], method, body)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://settings") as client:
        response = await client.request(method, url.path, params=query, json=body)
    payload = response.json()
    if response.is_error:
        raise HTTPException(response.status_code, payload.get("detail", "The device could not complete the change"))
    if not isinstance(payload, dict):
        raise HTTPException(502, "The selected device returned an invalid settings response")
    if route.path == "/plugins":
        payload["plugins"] = [
            {**entry, "settings": [field for field in entry.get("settings", []) if not field.get("secret")]}
            for entry in payload["plugins"]
        ]
    return payload


def _remote_prompt_walker(workspace: str):
    from kollabor_ai.prompt_sections import PromptSectionWalker
    from kollabor_config.config_utils import get_agent_tier_dirs

    from .routes.prompts import get_walker

    local = get_walker()
    return PromptSectionWalker(
        store=local.store,
        agent_manager=local.agent_manager,
        include_roots=tuple(root.resolve() for root in get_agent_tier_dirs(Path(workspace))),
    )


def _stored_prompt_preview(bundle: str, variant: str | None, walker) -> dict:
    """A remote preview reads stored text and never runs the prompt renderer."""
    from kollabor_ai.prompt_composition import added_sections_text
    from kollabor_ai.prompt_sections import SectionInfoError, count_tokens

    from .routes.prompts import _resolve_bundle

    _resolve_bundle(bundle, walker)
    try:
        prompt, _ = walker.base_prompt_info(bundle)
        added = added_sections_text(bundle, None, variant)
    except SectionInfoError as exc:
        raise HTTPException(404, str(exc)) from None
    if added:
        prompt = prompt.rstrip() + "\n\n" + added
    return {
        "bundle": bundle,
        "tokens": count_tokens(prompt),
        "prompt": prompt,
        "stored_only": True,
    }


def _plugin_settings(plugin_id: str, kind: str | None, method: str, values: object) -> dict:
    from kollabor_plugins.registry import plugin_entries
    from kollabor_plugins.settings import save

    from .routes.plugins import get_plugin_settings

    entry = next((item for item in plugin_entries() if item["id"] == plugin_id and item["kind"] == kind), None)
    if entry is None:
        raise HTTPException(404, "Plugin not found")
    prefix = f"plugin-values.{plugin_id}."

    def key(path: str) -> str:
        return path.removeprefix(prefix) if kind != "built-in" else path

    names = {
        key(field["path"]) for field in entry.get("settings", [])
        if not field.get("secret") and field.get("editable") and isinstance(field.get("path"), str)
    }
    if method == "PUT":
        if not isinstance(values, dict) or values.keys() - names:
            raise HTTPException(403, "Open this plugin on the target device to change those settings")
        try:
            save(plugin_id, values, kind="built-in" if kind == "built-in" else None)
        except ValueError:
            raise HTTPException(422, "The device refused these plugin settings") from None
    return {name: value for name, value in get_plugin_settings(plugin_id, kind).items() if name in names}
