"""Relevant skill nudges for Kollab help and creation requests (#2836)."""

import asyncio
from argparse import Namespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from kollabor.state.snapshots import SkillInfo, SkillListSnapshot
from kollabor_agent.runtime import AgentRuntime
from kollabor_events.models import EventType
from plugins.hub.plugin import HubPlugin


@pytest.mark.parametrize(
    ("message", "harness", "mascot"),
    [
        ("Build me a custom plugin", True, False),
        ("Build me a custom plugin for my Minecraft server", False, False),
        ("Create a new Kollab plugin", True, False),
        ("How do I set up my own network without kollabor.ai?", True, False),
        ("How do I use an independent network?", True, False),
        ("How do I schedule an agent job?", True, False),
        ("Create a custom mascot", False, True),
        ("How do I make a hat for my agent?", False, True),
        ("Add a hat to my agent", False, True),
        ("Give my agent a new look", False, True),
        ("How do I schedule a meeting?", False, False),
        ("What does Community-Care do?", False, False),
        ("How does Kollab implement its schedule parser?", False, False),
        ("Help me debug this unrelated codebase", False, False),
    ],
)
def test_skill_request_matchers_route_only_relevant_requests(message, harness, mascot):
    assert HubPlugin._is_kollabor_harness_help_request(message) is harness
    assert HubPlugin._is_kollabor_mascot_creation_request(message) is mascot


def _plugin_with_catalog(skill_names):
    event_bus = MagicMock()
    state_service = MagicMock()
    state_service.list_skills = AsyncMock(
        return_value=SkillListSnapshot(
            skills=[SkillInfo(name=name) for name in skill_names]
        )
    )
    llm_service = MagicMock()
    llm_service.inject_system_message = AsyncMock()
    event_bus.get_service.side_effect = {
        "state_service": state_service,
        "llm_service": llm_service,
    }.get
    plugin = HubPlugin(event_bus=event_bus)
    plugin._history_lock = asyncio.Lock()
    return plugin, event_bus, state_service, llm_service


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("message", "available", "expected"),
    [
        (
            "Build me a custom plugin",
            ["kollabor-harness", "mascot-creation"],
            ["kollabor-harness"],
        ),
        (
            "Create a custom mascot",
            ["kollabor-harness", "mascot-creation"],
            ["mascot-creation"],
        ),
        (
            "Make a mascot and set up my own network",
            ["kollabor-harness", "mascot-creation"],
            ["kollabor-harness", "mascot-creation"],
        ),
        ("Build me a custom plugin", ["mascot-creation"], []),
        ("Create a custom mascot", ["kollabor-harness"], []),
    ],
)
async def test_nudge_names_only_relevant_skills_in_the_active_catalog(
    message, available, expected
):
    plugin, _, state_service, llm_service = _plugin_with_catalog(available)
    data = {"message": message}

    result = await plugin._kollabor_skill_nudge_on_input(data)

    assert result is data
    state_service.list_skills.assert_awaited_once_with()
    if not expected:
        llm_service.inject_system_message.assert_not_awaited()
        return

    llm_service.inject_system_message.assert_awaited_once()
    message_text = llm_service.inject_system_message.await_args.args[0]
    assert all(f"`{name}`" in message_text for name in expected)
    assert "Read each skill's listed SKILL.md path" in message_text
    assert llm_service.inject_system_message.await_args.kwargs == {
        "subtype": "kollabor_skill_nudge"
    }


@pytest.mark.asyncio
async def test_unrelated_mascot_request_does_not_get_nudge():
    plugin, _, state_service, llm_service = _plugin_with_catalog(
        ["kollabor-harness", "mascot-creation"]
    )

    await plugin._kollabor_skill_nudge_on_input(
        {"message": "Create a mascot for my bakery"}
    )

    state_service.list_skills.assert_not_awaited()
    llm_service.inject_system_message.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("message", ["/connect", "<sys_msg>service state</sys_msg>"])
async def test_slash_commands_and_system_messages_do_not_nudge(message):
    plugin, _, state_service, llm_service = _plugin_with_catalog(
        ["kollabor-harness", "mascot-creation"]
    )

    await plugin._kollabor_skill_nudge_on_input({"message": message})

    state_service.list_skills.assert_not_awaited()
    llm_service.inject_system_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_missing_state_or_llm_service_skips_nudge():
    event_bus = MagicMock()
    state_service = MagicMock()
    state_service.list_skills = AsyncMock(
        return_value=SkillListSnapshot(skills=[SkillInfo(name="kollabor-harness")])
    )
    event_bus.get_service.side_effect = {"state_service": state_service}.get
    plugin = HubPlugin(event_bus=event_bus)
    plugin._history_lock = asyncio.Lock()
    data = {"message": "How do I schedule an agent job?"}

    result = await plugin._kollabor_skill_nudge_on_input(data)

    assert result is data
    state_service.list_skills.assert_awaited_once_with()

    event_bus.get_service.side_effect = {"state_service": None}.get
    result = await plugin._kollabor_skill_nudge_on_input(data)

    assert result is data


@pytest.mark.asyncio
@pytest.mark.parametrize("failing_service", ["state_service", "llm_service"])
async def test_service_lookup_failure_preserves_input_without_logging_it(
    failing_service, caplog
):
    message = "How do I schedule the private agent job 9472?"
    event_bus = MagicMock()
    state_service = MagicMock()
    state_service.list_skills = AsyncMock(
        return_value=SkillListSnapshot(skills=[SkillInfo(name="kollabor-harness")])
    )
    llm_service = MagicMock()
    llm_service.inject_system_message = AsyncMock()

    def get_service(name):
        if name == failing_service:
            raise RuntimeError(message)
        return {"state_service": state_service, "llm_service": llm_service}.get(name)

    event_bus.get_service.side_effect = get_service
    plugin = HubPlugin(event_bus=event_bus)
    plugin._history_lock = asyncio.Lock()
    data = {"message": message}

    result = await plugin._kollabor_skill_nudge_on_input(data)

    assert result is data
    assert message not in caplog.text
    llm_service.inject_system_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_unavailable_skill_catalog_skips_without_logging_input(caplog):
    message = "How do I schedule the private agent job 9472?"
    plugin, _, state_service, llm_service = _plugin_with_catalog(["kollabor-harness"])
    state_service.list_skills.side_effect = RuntimeError(message)

    result = await plugin._kollabor_skill_nudge_on_input({"message": message})

    assert result == {"message": message}
    llm_service.inject_system_message.assert_not_awaited()
    assert message not in caplog.text


@pytest.mark.asyncio
async def test_injection_failure_does_not_log_user_input(caplog):
    message = "Please check my own network node 9472"
    plugin, _, _, llm_service = _plugin_with_catalog(["kollabor-harness"])
    llm_service.inject_system_message.side_effect = RuntimeError(message)
    data = {"message": message}

    result = await plugin._kollabor_skill_nudge_on_input(data)

    assert result is data
    assert message not in caplog.text


@pytest.mark.asyncio
async def test_solo_agent_registers_the_skill_nudge_outside_mesh_hooks():
    event_bus = MagicMock()
    event_bus.register_hook = AsyncMock()
    plugin = HubPlugin(event_bus=event_bus, config={"plugins": {"hub": {}}})
    plugin._identity = AgentRuntime(name="t", identity="bismuth", solo=True)
    plugin._cli_args = Namespace(attach=True)

    await plugin.register_hooks()

    registered = [call.args[0] for call in event_bus.register_hook.await_args_list]
    nudge = next(
        hook for hook in registered if hook.name == "hub_contextual_skill_nudge"
    )
    assert nudge.event_type == EventType.USER_INPUT_POST
    assert nudge.callback.__name__ == "_kollabor_skill_nudge_on_input"
