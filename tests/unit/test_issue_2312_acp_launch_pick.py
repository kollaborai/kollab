"""A harness takes its saved model and effort while it starts, before it is ready for a turn (#2312).

The engine hands the pick over in KOLLAB_ACP_LAUNCH_PICK because a harness refuses --model/--effort. The daemon
turns it into the session's options for that profile; the orchestrator applies them in start(), ahead of the
"ready" lifecycle, so a mesh message cannot reach the harness on its default model first."""

import json
from types import SimpleNamespace

import pytest

from kollabor.application import TerminalLLMChat
from kollabor.llm import acp_orchestrator as mod
from kollabor_ai.profile_manager import LLMProfile
from tests.unit.test_acp_orchestrator import Bus, FakeRunner


def options():
    return [
        {"id": "model", "category": "model", "type": "select", "currentValue": "sonnet",
         "options": [{"value": "sonnet"}, {"value": "opus-x"}]},
        {"id": "effort", "category": "thought_level", "type": "select", "currentValue": "high",
         "options": [{"value": "high"}, {"value": "max"}]},
    ]


def test_the_environment_pick_becomes_the_sessions_options_and_is_spent(monkeypatch):
    orchestrator = SimpleNamespace(_session_options={})
    monkeypatch.setenv("KOLLAB_ACP_LAUNCH_PICK", json.dumps({"profile": "harness", "model": "opus-x", "effort": "max"}))
    TerminalLLMChat._seed_acp_launch_pick(orchestrator, "harness")
    assert orchestrator._session_options == {"harness": {"model": "opus-x", "effort": "max"}}
    import os

    assert "KOLLAB_ACP_LAUNCH_PICK" not in os.environ  # a restart of this process must not replay it


@pytest.mark.parametrize("raw", ["", "not json", json.dumps({"profile": "other", "model": "m"}), json.dumps([1])])
def test_a_missing_foreign_or_broken_pick_is_ignored(monkeypatch, raw):
    orchestrator = SimpleNamespace(_session_options={})
    monkeypatch.setenv("KOLLAB_ACP_LAUNCH_PICK", raw)
    TerminalLLMChat._seed_acp_launch_pick(orchestrator, "harness")
    assert orchestrator._session_options == {}


@pytest.mark.asyncio
async def test_the_harness_takes_the_pick_before_it_is_ready_for_a_turn(tmp_path, monkeypatch):
    monkeypatch.setattr("kollabor_config.config_utils.get_project_data_dir", lambda: tmp_path / "data")
    events: list[str] = []
    live = options()

    class Runner(FakeRunner):
        def advertised_config_options(self):
            return [dict(o) for o in live]

        async def set_config_option(self, config_id, value):
            events.append(f"set {config_id}={value}")
            next(o for o in live if o["id"] == config_id)["currentValue"] = value
            return self.advertised_config_options()

    monkeypatch.setattr(mod, "ACPRunner", Runner)
    orchestrator = mod.ACPOrchestrator(Bus())
    orchestrator._options_path = tmp_path / "options.json"
    real_publish = orchestrator._publish_runner_ready

    def publish(runner):  # the harness is announced as ready, and can be handed a turn, only from here
        events.append("ready")
        return real_publish(runner)

    orchestrator._publish_runner_ready = publish
    orchestrator._session_options["harness"] = {"model": "opus-x", "effort": "max"}  # what the seed sets
    await orchestrator.start(LLMProfile(name="harness", provider="acp", command=("fake",)))
    assert events.index("set model=opus-x") < events.index("set effort=max") < events.index("ready")
    assert [o["currentValue"] for o in live] == ["opus-x", "max"]
    assert orchestrator.restore_notices == []
