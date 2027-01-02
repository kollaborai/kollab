"""A plugin's agent run can start on one exact login, model and effort, the way a chat does."""

import asyncio
from types import SimpleNamespace

import pytest
from kollabor_engine import plugin_agent_runs

from kollabor_plugins.agent_runs import Refused, check_request

BODY = {"brief": "Do it", "folder": "/tmp"}


def spec(**changes):
    return check_request("create-plugin", {"agents"}, {**BODY, **changes})


@pytest.mark.parametrize("picked, sent", [
    ({"loadout": "openai-oauth", "model": "gpt-6-luna", "effort": "high"}, {"model": "gpt-6-luna", "effort": "high"}),
    ({"loadout": "openai-oauth", "model": "gpt-6-luna"}, {"model": "gpt-6-luna"}),
    ({"loadout": "Everyday"}, {}),
])
def test_the_agent_starts_on_the_model_that_was_picked(monkeypatch, tmp_path, picked, sent):
    started = {}

    class Pool:
        async def spawn(self, _session_id, **options):
            started.update(options)
            return SimpleNamespace(pid=1, process_started_at=1.0)

        async def detach(self, _session_id):
            pass

    monkeypatch.setattr(plugin_agent_runs, "get_daemon_pool", Pool)
    monkeypatch.setattr(plugin_agent_runs.plugin_runs, "set_process", lambda *_args: None)
    monkeypatch.setattr(plugin_agent_runs.plugin_runs, "read_row", lambda *_args: None)
    asyncio.run(plugin_agent_runs._launch(tmp_path / "runs.json", "run", "plugin-1", spec(**picked), {}))
    assert started["profile"] == picked["loadout"]
    assert {key: started[key] for key in ("model", "effort") if key in started} == sent


@pytest.mark.parametrize("bad", [
    {"model": "gpt-6"}, {"effort": "high"}, {"loadout": "a", "model": "--yolo"}, {"loadout": "a", "model": 7},
    {"loadout": "a", "effort": "-x"}, {"loadout": "a", "model": ""},
])
def test_a_model_needs_its_login_and_must_be_a_plain_name(bad):
    with pytest.raises(Refused):
        spec(**bad)
