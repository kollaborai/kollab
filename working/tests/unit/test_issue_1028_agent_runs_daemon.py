"""The run's own daemon: limits on model calls, tool scope and tool HOME (refs #1028)."""

import asyncio
import json
import time

import pytest

from kollabor_agent.runtime import get_agent_tool_scope
from kollabor_agent.shell_executor import ShellExecutor
from kollabor_ai.api_communication_service import APICommunicationService
from kollabor_config import plugin_runs


@pytest.fixture
def run(tmp_path, monkeypatch):
    path = tmp_path / "runs.json"
    plugin_runs.add_row(path, {"run_id": "r1", "status": "running", "deadline": time.time() + 30,
                               "max_tokens": 10, "input": 0, "output": 0})
    monkeypatch.setenv(plugin_runs.RUN_FILE_ENV, str(path))
    monkeypatch.setenv(plugin_runs.RUN_ID_ENV, "r1")
    return path


def _service(monkeypatch, delay=0.0):
    async def fake(self, *args, **kwargs):
        await asyncio.sleep(delay)
        self.last_token_usage = {"prompt_tokens": 7, "completion_tokens": 5}
        return "hi"

    monkeypatch.setattr(APICommunicationService, "_call_llm", fake)
    return APICommunicationService.__new__(APICommunicationService)


def test_second_request_over_the_cap_is_refused(run, monkeypatch):
    service = _service(monkeypatch)
    assert asyncio.run(service.call_llm([])) == "hi"
    with pytest.raises(plugin_runs.RunEnded):
        asyncio.run(service.call_llm([]))
    assert plugin_runs.read_row(run, "r1")["status"] == "capped"


def test_a_request_is_cut_off_at_the_deadline(run, monkeypatch):
    plugin_runs.update_row(run, "r1", deadline=time.time() + 0.05)
    service = _service(monkeypatch, delay=5)
    with pytest.raises(plugin_runs.RunEnded):
        asyncio.run(service.call_llm([]))
    assert plugin_runs.read_row(run, "r1")["status"] == "timeout"


def test_run_tool_list_narrows_the_bundle(monkeypatch):
    monkeypatch.setenv("KOLLAB_PLUGIN_RUN_TOOLS", json.dumps(["file-read"]))

    class Agent:
        tools = ["file-read", "terminal"]

    assert get_agent_tool_scope(Agent()) == ["file-read"]
    assert get_agent_tool_scope(None) == ["file-read"]


def test_tool_commands_get_the_scratch_home(tmp_path, monkeypatch):
    monkeypatch.setenv("KOLLAB_PLUGIN_TOOL_HOME", str(tmp_path))
    result = asyncio.run(ShellExecutor().run_argv(["/bin/sh", "-c", "echo $HOME"], cwd=tmp_path))
    assert result.stdout.strip() == str(tmp_path)
