"""ACP team sessions receive the same identity as native sessions."""
from types import SimpleNamespace

import pytest

from kollabor.llm import acp_orchestrator as mod
from kollabor_ai.profile_manager import LLMProfile
from plugins.hub import plugin as hub_module
from plugins.hub.plugin import HubPlugin
from tests.unit.test_acp_orchestrator import Bus, FakeRunner


class IdentityRunner(FakeRunner):
    async def start(self, binding=None):
        self.started = True
        self.state = "ready"


@pytest.mark.asyncio
@pytest.mark.parametrize("with_identity", [True, False])
async def test_acp_start_includes_persona_and_brief(monkeypatch, tmp_path, with_identity):
    monkeypatch.setattr("kollabor_config.config_utils.get_project_data_dir", lambda: tmp_path)
    monkeypatch.setattr(mod, "ACPRunner", IdentityRunner)
    persona = SimpleNamespace(name="chief", display_name="Chief", role="Lead", prompt="Guide the team")
    monkeypatch.setattr(hub_module, "find_persona", lambda *_: persona if with_identity else None)
    if with_identity:
        monkeypatch.setenv("KOLLAB_LAUNCH_BRIEF", "Report to the human")
    else:
        monkeypatch.delenv("KOLLAB_LAUNCH_BRIEF", raising=False)
    hub = HubPlugin.__new__(HubPlugin)
    hub._identity = SimpleNamespace(identity="chief", tags={})
    hub._persona_ref = "chief"
    hub._presence = None
    bus = Bus()
    orch = mod.ACPOrchestrator(bus, identity="chief", hub_plugin=hub)
    await orch.start(LLMProfile(name="fake", provider="acp", command=("fake",)))
    try:
        preface = orch._runner._preface
        baseline = (
            "You are chief, an agent on the Kollab mesh. Your harness owns your tools, "
            "login and context. The final message of a turn answering a Hub request is returned "
            "to its requester automatically on that thread; do not send the final answer with hub_msg. "
            "Replies and broadcasts get no automatic answer. Use hub_msg, hub_ask, hub_status and "
            "hub_agents to collaborate, and task_checkpoint and task_complete for Hub tasks given to you. "
            "A thread handle may be used only after you received or started it."
        )
        if with_identity:
            assert "Guide the team" in preface
            assert "Report to the human" in preface
        else:
            assert preface == baseline
    finally:
        await orch.close()
