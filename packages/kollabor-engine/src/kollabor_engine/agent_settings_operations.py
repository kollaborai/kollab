"""Typed operations run by the daemon that owns the selected agent."""

import asyncio
import logging
import re
from collections import Counter

from fastapi import HTTPException

from .device_edit_policy import remote_edits_allowed

METHOD = "agent_settings"
READ_OPERATIONS = frozenset(
    {"access", "definition", "tools", "skills", "profiles", "types", "type", "type_versions", "read_panel", "resource",
     "adapter_install_state"}
)
# "voice" asks and changes: voice_here.answer knows which is which.
WRITE_OPERATIONS = frozenset(
    {"save_prompt", "save_definition", "create_type", "save_type", "restore_type", "save_panel", "session_profile",
     "adapter_install"}
)
OPERATIONS = READ_OPERATIONS | WRITE_OPERATIONS | {"voice"}

_adapter_install_states: dict[str, dict[str, str]] = {}
_adapter_install_tasks: set[asyncio.Task] = set()
logger = logging.getLogger(__name__)


async def _install_adapter(adapter: str) -> None:
    from .routes.profiles import install_builtin_acp_adapter

    try:
        result = await install_builtin_acp_adapter(adapter)
        if result.get("success"):
            _adapter_install_states[adapter] = {"state": "done", "message": ""}
        else:
            _adapter_install_states[adapter] = {
                "state": "failed", "message": result.get("message") or "Adapter installation failed."
            }
    except Exception:
        logger.exception("Adapter installation failed")
        _adapter_install_states[adapter] = {"state": "failed", "message": "Adapter installation failed."}


_TEMPLATE_TAG = re.compile(r"<trender\b[^>]*?(?:/>|>.*?</trender\s*>)", re.IGNORECASE | re.DOTALL)
_TEMPLATE_START = re.compile(r"<trender\b", re.IGNORECASE)


def allow_prompt_templates(body: object, previous: str = "") -> None:
    """Permit prose edits around existing role directives, never new directives."""
    if isinstance(body, str):
        tags = _TEMPLATE_TAG.findall(body)
        if len(_TEMPLATE_START.findall(body)) != len(tags) or Counter(tags) - Counter(_TEMPLATE_TAG.findall(previous)):
            raise HTTPException(403, "Change dynamic prompt directives on the target device")
    elif isinstance(body, dict):
        for value in body.values():
            allow_prompt_templates(value, previous=previous)
    elif isinstance(body, list):
        for value in body:
            allow_prompt_templates(value, previous=previous)


async def run_operation(
    operation: str,
    data: dict,
    *,
    workspace: str,
    agent: str,
    open_trust: bool,
    state=None,
) -> dict:
    from .routes import agent_types, agents, profiles

    writable = open_trust and remote_edits_allowed()
    if operation == "access":
        return {"remote_edits": writable}
    if operation in {"resource", "read_panel", "voice"} and not open_trust:
        raise HTTPException(403, "Open network trust is required to inspect device settings")
    if operation in WRITE_OPERATIONS and not writable:
        raise HTTPException(403, "Remote settings editing is disabled on this device")

    if operation in {"adapter_install", "adapter_install_state"}:
        from kollabor.llm.acp_bridge import ACPProfile

        adapter = data.get("adapter")
        if not isinstance(adapter, str) or adapter not in ACPProfile.BUILTIN_PROFILES:
            raise HTTPException(400, "Unknown adapter.")
        current = _adapter_install_states.get(adapter, {"state": "idle", "message": ""})
        if operation == "adapter_install" and current["state"] != "installing":
            current = {"state": "installing", "message": ""}
            _adapter_install_states[adapter] = current
            task = asyncio.create_task(_install_adapter(adapter))
            _adapter_install_tasks.add(task)
            task.add_done_callback(_adapter_install_tasks.discard)
        return current.copy()

    if operation == "session_profile":
        from .routes.sessions import SetProfileRequest

        try:
            request = SetProfileRequest.model_validate(data)
        except ValueError:
            raise HTTPException(400, "Invalid session profile") from None
        if state is None:
            raise HTTPException(503, "The device's session is unavailable")
        try:
            profile = await state.set_active_profile(request.name, model=request.model, effort=request.effort)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        return profile.to_dict()
    if operation == "voice":
        from .voice_here import answer

        return await answer(data, writable=writable)
    if operation == "resource":
        from .device_settings_resources import call_device_resource

        return await call_device_resource(data, workspace=workspace, writable=writable)
    if operation in {"read_panel", "save_panel"}:
        return await _device_panel(operation, data, state, writable)
    if operation == "definition":
        return await agents.get_agent_definition(agent, workspace)
    if operation == "tools":
        return await agents.list_tools()
    if operation == "skills":
        return await agents.list_skills(workspace)
    if operation == "profiles":
        # The Agent Type editor needs only provider/model catalog labels.
        manager = await asyncio.to_thread(profiles._folder_profile_manager, workspace)
        catalog = await asyncio.to_thread(manager.list_profiles)
        return {
            "profiles": [
                {"name": profile.name, "provider": profile.provider, "model": profile.model}
                for profile in catalog
            ]
        }
    if operation == "types":
        return await agent_types.list_agent_types(workspace)

    slug = data.get("slug")
    if operation in {"type", "type_versions", "save_type", "restore_type"} and not isinstance(slug, str):
        raise HTTPException(400, "An Agent Type is required")
    if operation == "type":
        return await agent_types.get_agent_type(slug, workspace)
    if operation == "type_versions":
        return await agent_types.list_agent_type_versions(slug)

    body = data.get("body")
    if not isinstance(body, dict):
        raise HTTPException(400, "Settings must be an object")
    if operation in {"save_prompt", "save_definition"} and body.get("scope") == "global":
        from kollabor_config.managed_config import read_managed_config

        managed = read_managed_config()
        if managed and any(path.startswith(f"agents/{agent}/") for path in managed.files):
            raise HTTPException(403, "This agent's global definition is managed by the network")
    if operation == "save_prompt":
        current = await agents.get_agent_definition(agent, workspace)
        allow_prompt_templates(body.get("text"), previous=current["system_prompt"])
        return await agents.put_agent_prompt(agent, {**body, "workspace": workspace})
    if operation == "save_definition":
        return await agents.put_agent_definition(agent, {**body, "workspace": workspace})
    if operation in {"create_type", "save_type"}:
        allow_prompt_templates(body.get("sections"))
    if operation == "create_type":
        return await agent_types.create_agent_type(body)
    if operation == "save_type":
        return await agent_types.put_agent_type(slug, body)
    if operation == "restore_type":
        version = data.get("version")
        if type(version) is not int:
            raise HTTPException(400, "An Agent Type version is required")
        return await agent_types.restore_agent_type_version(slug, str(version), body)
    raise HTTPException(400, "Unknown agent settings operation")


async def _device_panel(operation: str, data: dict, state, writable: bool) -> dict:
    from kollabor.panels import PanelError

    panel = data.get("panel")
    if panel not in ("config", "voice", "connect"):
        raise HTTPException(403, "Open this setting on the target device to continue")
    if state is None:
        raise HTTPException(503, "The device's settings service is unavailable")
    try:
        description = await state.get_panel(panel)
        if panel == "connect":
            if operation == "read_panel":
                _remote_network_panel(description, writable)
                return description
            body = data.get("body")
            if data.get("action") != "rename" or not isinstance(body, dict):
                raise HTTPException(403, "Change network access on the target device")
            result = await state.panel_action(panel, "rename", {"name": body.get("name")})
            if isinstance(result.get("panel"), dict):
                _remote_network_panel(result["panel"], writable)
            return result
        sections = _remote_form(description)
        if operation == "read_panel":
            if not writable:
                description["actions"] = []
                for section in sections:
                    for field in section["fields"]:
                        field["editable"] = False
            return description
        body = data.get("body")
        changes = body.get("changes") if isinstance(body, dict) else None
        fields = {field["path"] for section in sections for field in section["fields"]}
        if not isinstance(changes, dict) or changes.keys() - fields:
            raise HTTPException(403, "These settings must be changed on the target device")
        allow_prompt_templates(changes)
        result = await state.panel_action(panel, "save", body)
        if isinstance(result.get("panel"), dict):
            _remote_form(result["panel"])
        return result
    except PanelError as exc:
        raise HTTPException(exc.status, exc.message) from None


def _remote_form(description: dict) -> list:
    """Leave out secrets, and row buttons: they work only on the computer they are about."""
    description.pop("poll", None)
    sections = description.get("sections", [])
    for section in sections:
        section["fields"] = [field for field in section["fields"] if not field.get("secret")]
        for field in section["fields"]:
            if field.pop("actions", None):
                field["help"] = "Change this in Settings on that computer."
    return sections


def _remote_network_panel(description: dict, writable: bool) -> None:
    # Expose membership and trust as data. Admission, trust, knocks and halt
    # controls remain on the host that owns the network.
    description.update(rows=[], row_actions=[], toolbar_actions=[])
    description["controls"] = [
        {**field, "editable": writable if field["path"] == "name" else False}
        for field in description.get("controls", [])
        if field["path"] in {"name", "level"}
    ]
