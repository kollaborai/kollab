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


class RecordingOrchestrator:
    """Stands in for the ACP orchestrator: records how the daemon starts the harness."""

    starts: list = []

    def __init__(self, *_args, **_kwargs):
        self._session_options = {}

    async def start(self, profile, **kwargs):
        RecordingOrchestrator.starts.append((profile.name, dict(self._session_options), kwargs))


async def start_daemon_harness(monkeypatch, picked: str):
    from kollabor.llm import acp_orchestrator as orchestrator_module

    RecordingOrchestrator.starts = []
    monkeypatch.setattr(orchestrator_module, "ACPOrchestrator", RecordingOrchestrator)
    if picked:
        monkeypatch.setenv("KOLLAB_ACP_LAUNCH_PICK", picked)
    else:
        monkeypatch.delenv("KOLLAB_ACP_LAUNCH_PICK", raising=False)
    app = TerminalLLMChat.__new__(TerminalLLMChat)
    app._attach_to = None
    app.acp_orchestrator = None
    app.args = SimpleNamespace(as_identity="citrine")
    app.profile_manager = SimpleNamespace(get_active_profile=lambda: SimpleNamespace(name="harness", provider="acp"))
    app.event_bus = SimpleNamespace(get_service=lambda name: None, register_service=lambda *a, **k: None)
    app._acp_permission_decider = None
    app._startup_acp_loadout = ("harness", "loadout-model", "max")  # the startup loadout names this same harness
    await app._initialize_acp_orchestrator()
    return RecordingOrchestrator.starts[0]


@pytest.mark.asyncio
async def test_a_handed_over_pick_outranks_the_startup_loadout(monkeypatch):
    pick = json.dumps({"profile": "harness", "model": "opus-x", "effort": "high"})
    name, options, kwargs = await start_daemon_harness(monkeypatch, pick)
    # the loadout would clear the session's options and start the harness on a model nobody picked for this agent
    assert (name, options, kwargs) == ("harness", {"harness": {"model": "opus-x", "effort": "high"}}, {})


@pytest.mark.asyncio
async def test_without_a_pick_the_startup_loadout_still_applies(monkeypatch):
    name, options, kwargs = await start_daemon_harness(monkeypatch, "")
    assert kwargs == {"loadout": ("loadout-model", "max")} and options == {}


def harness_with(monkeypatch, tmp_path, *, refuse: bool = False, during_start=None):
    """An orchestrator over a fake runner whose options the test can watch, refuse and interrupt."""
    monkeypatch.setattr("kollabor_config.config_utils.get_project_data_dir", lambda: tmp_path / "data")
    live = options()
    events: list[str] = []

    class Runner(FakeRunner):
        def advertised_config_options(self):
            return [dict(o) for o in live]

        async def set_config_option(self, config_id, value):
            if during_start is not None:
                during_start()
            if refuse:
                raise RuntimeError(f"ACP config value is not advertised: {config_id}={value}")
            next(o for o in live if o["id"] == config_id)["currentValue"] = value
            return self.advertised_config_options()

    monkeypatch.setattr(mod, "ACPRunner", Runner)
    orchestrator = mod.ACPOrchestrator(Bus())
    orchestrator._options_path = tmp_path / "options.json"
    orchestrator._session_options["harness"] = {"model": "opus-x", "effort": "max"}
    return orchestrator, live, events


@pytest.mark.asyncio
async def test_a_refused_handed_over_pick_is_announced_and_leaves_the_harness_on_its_own(tmp_path, monkeypatch):
    orchestrator, live, _ = harness_with(monkeypatch, tmp_path, refuse=True)
    await orchestrator.start(LLMProfile(name="harness", provider="acp", command=("fake",)))
    assert [o["currentValue"] for o in live] == ["sonnet", "high"]  # still its own: the engine reads this back
    assert any(n.startswith("model opus-x was not applied") for n in orchestrator.restore_notices)


@pytest.mark.asyncio
async def test_no_turn_is_admitted_between_the_hub_join_and_ready(tmp_path, monkeypatch):
    refused: list[str] = []
    holder: dict = {}

    def try_a_mesh_message():
        # runs while the harness is taking its pick: after its hub binding is made, before it is announced ready
        try:
            holder["o"].admit("a peer asks something", request_id="r1", source="agent")
        except mod.ACPError as exc:
            refused.append(str(exc))

    orchestrator, _, _ = harness_with(monkeypatch, tmp_path, during_start=try_a_mesh_message)
    holder["o"] = orchestrator
    await orchestrator.start(LLMProfile(name="harness", provider="acp", command=("fake",)))
    assert refused and all("not active" in reason for reason in refused)  # refused, never run on the default model
    assert orchestrator.active  # and admitted once it is ready


def test_a_pick_naming_only_the_effort_keeps_the_startup_loadouts_model(monkeypatch):
    orchestrator = SimpleNamespace(_session_options={})
    monkeypatch.setenv("KOLLAB_ACP_LAUNCH_PICK", json.dumps({"profile": "harness", "model": "", "effort": "max"}))
    assert TerminalLLMChat._seed_acp_launch_pick(orchestrator, "harness", ("loadout-model", "low")) is True
    # the explicit field wins, the other is inherited: the harness is never left on its own default model
    assert orchestrator._session_options == {"harness": {"effort": "max", "model": "loadout-model"}}


def test_a_pick_naming_only_the_model_keeps_the_startup_loadouts_effort(monkeypatch):
    orchestrator = SimpleNamespace(_session_options={})
    monkeypatch.setenv("KOLLAB_ACP_LAUNCH_PICK", json.dumps({"profile": "harness", "model": "opus-x", "effort": ""}))
    TerminalLLMChat._seed_acp_launch_pick(orchestrator, "harness", ("loadout-model", "low"))
    assert orchestrator._session_options == {"harness": {"model": "opus-x", "effort": "low"}}


def test_a_full_pick_ignores_the_loadout_and_no_loadout_adds_nothing(monkeypatch):
    full = json.dumps({"profile": "harness", "model": "opus-x", "effort": "high"})
    for loadout in (("loadout-model", "low"), None):
        orchestrator = SimpleNamespace(_session_options={})
        monkeypatch.setenv("KOLLAB_ACP_LAUNCH_PICK", full)
        TerminalLLMChat._seed_acp_launch_pick(orchestrator, "harness", loadout)
        assert orchestrator._session_options == {"harness": {"model": "opus-x", "effort": "high"}}
