"""A team member's persona prompt and team brief stay in its system prompt (#3063).

They are the agent's identity: they must reach the model on every call, survive a
compaction that leaves no system message at the head of the history, and survive the
agent leaving the hub.
"""

import asyncio
from types import SimpleNamespace

import pytest

from kollabor_events.data_models import ConversationMessage
from kollabor_events.models import EventType
from plugins.hub import plugin as hub_module
from plugins.hub.plugin import HubPlugin

PERSONA_PROMPT = "You are the Chief of Staff. You run the principal's day."
BRIEF = "--- team: staff ---\nyour identity: chief-of-staff\nyou report to: the human\n--- end team ---"


class _LlmService:
    def __init__(self, history):
        self.conversation_history = history


class _Bus:
    """Records hooks the way the real bus does, and runs the LLM_REQUEST_PRE ones."""

    def __init__(self, history):
        self.llm_service = _LlmService(history)
        self.hooks = {}

    def get_service(self, name):
        return self.llm_service if name == "llm_service" else None

    async def register_hook(self, hook):
        self.hooks[hook.name] = hook

    async def unregister_hook(self, _plugin_name, name):
        self.hooks.pop(name, None)

    async def before_llm_call(self):
        pre = [h for h in self.hooks.values() if h.event_type == EventType.LLM_REQUEST_PRE]
        for hook in sorted(pre, key=lambda h: -h.priority):
            try:
                await hook.callback({})
            except Exception:  # a hook that cannot run here must not hide the identity result
                pass


def _plugin(history, monkeypatch):
    persona = SimpleNamespace(
        name="chief-of-staff", display_name="Chief of Staff", role="Lead", prompt=PERSONA_PROMPT,
        roster=None, skills=[],
    )
    monkeypatch.setattr(hub_module, "find_persona", lambda *_a, **_k: persona)
    monkeypatch.setenv("KOLLAB_LAUNCH_BRIEF", BRIEF)
    plugin = HubPlugin.__new__(HubPlugin)
    plugin.name = "hub"
    plugin._identity = SimpleNamespace(identity="chief-of-staff", is_coordinator=False, solo=False)
    plugin._persona_ref = "chief-of-staff"
    plugin._roster = []
    plugin.config = None
    plugin._task_ledger = None
    plugin._scratchpad = None
    plugin._vault = None
    plugin._change_feed = None
    plugin.event_bus = _Bus(history)
    return plugin


def _system_text(bus):
    return "\n".join(m.content for m in bus.llm_service.conversation_history if m.role == "system")


def _run(plugin, coro):
    return asyncio.run(coro)


def test_identity_is_in_the_system_prompt_once_across_calls(monkeypatch):
    history = [ConversationMessage(role="system", content="base prompt")]
    plugin = _plugin(history, monkeypatch)
    asyncio.run(plugin._register_identity_hook())
    asyncio.run(plugin._register_mesh_hooks())
    for _ in range(3):
        asyncio.run(plugin.event_bus.before_llm_call())
    text = _system_text(plugin.event_bus)
    assert text.count(PERSONA_PROMPT) == 1
    assert text.count("you report to: the human") == 1
    assert history[0].content.startswith("base prompt")


def test_identity_returns_after_compaction_leaves_no_system_message(monkeypatch):
    history = [ConversationMessage(role="system", content="base prompt")]
    plugin = _plugin(history, monkeypatch)
    asyncio.run(plugin._register_identity_hook())
    asyncio.run(plugin._register_mesh_hooks())
    asyncio.run(plugin.event_bus.before_llm_call())
    # a compaction that replaces the whole history with a summary
    history[:] = [ConversationMessage(role="user", content="summary of earlier work")]
    asyncio.run(plugin.event_bus.before_llm_call())
    text = _system_text(plugin.event_bus)
    assert PERSONA_PROMPT in text
    assert "you report to: the human" in text


def test_identity_survives_leaving_the_hub(monkeypatch):
    history = [ConversationMessage(role="system", content="base prompt")]
    plugin = _plugin(history, monkeypatch)
    plugin._relay_startup_task = None
    plugin._relay_agent = None
    plugin._election = None
    plugin._presence = None
    asyncio.run(plugin._register_identity_hook())
    asyncio.run(plugin._register_mesh_hooks())
    asyncio.run(plugin.set_solo(True))
    asyncio.run(plugin.event_bus.before_llm_call())
    text = _system_text(plugin.event_bus)
    assert PERSONA_PROMPT in text
    assert "you report to: the human" in text
    # off the hub, the mesh instructions are gone
    assert "<hub_msg" not in text


@pytest.mark.parametrize("solo", [False, True])
def test_no_persona_no_identity_block(monkeypatch, solo):
    history = [ConversationMessage(role="system", content="base prompt")]
    plugin = _plugin(history, monkeypatch)
    monkeypatch.setattr(hub_module, "find_persona", lambda *_a, **_k: None)
    monkeypatch.delenv("KOLLAB_LAUNCH_BRIEF", raising=False)
    plugin._relay_startup_task = None
    plugin._relay_agent = None
    plugin._election = None
    plugin._presence = None
    asyncio.run(plugin._register_identity_hook())
    asyncio.run(plugin._register_mesh_hooks())
    if solo:
        asyncio.run(plugin.set_solo(True))
    asyncio.run(plugin.event_bus.before_llm_call())
    assert "your identity" not in _system_text(plugin.event_bus)
