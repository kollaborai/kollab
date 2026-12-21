"""Plugin agent runs: run table, limits, request checks and environment (refs #1028)."""

import time

import pytest

from kollabor_config import plugin_runs
from kollabor_plugins import agent_runs


def _table(tmp_path, **overrides):
    path = tmp_path / "run" / "runs.json"
    row = {"run_id": "r1", "session_id": "s1", "status": "running",
           "deadline": time.time() + 60, "max_tokens": 100, "input": 0, "output": 0}
    row.update(overrides)
    plugin_runs.add_row(path, row)
    return path, plugin_runs.RunGuard(path, "r1")


def test_cap_refuses_further_requests_and_records_usage(tmp_path):
    path, guard = _table(tmp_path)
    guard.check()
    guard.add(80, 30)
    with pytest.raises(plugin_runs.RunEnded):
        guard.check()
    row = plugin_runs.read_row(path, "r1")
    assert row["status"] == "capped"
    assert row["result"]["usage"] == {"input": 80, "output": 30}
    assert row["finished_at"]


def test_deadline_reads_timeout(tmp_path):
    path, guard = _table(tmp_path, deadline=time.time() - 1)
    with pytest.raises(plugin_runs.RunEnded):
        guard.check()
    assert plugin_runs.read_row(path, "r1")["status"] == "timeout"


def test_first_end_state_wins(tmp_path):
    path, guard = _table(tmp_path)
    guard.finish("done", final_text="ok")
    guard.finish("failed")
    row = plugin_runs.read_row(path, "r1")
    assert (row["status"], row["result"]["final_text"]) == ("done", "ok")


GRANTS = ("agents", "secret:GH")


def _check(**body):
    return agent_runs.check_request("pr-chain", GRANTS, {"brief": "go", "folder": "/tmp", **body})


def test_defaults_to_ask():
    assert _check()["approval"] == "ask"


def test_trust_all_needs_unattended():
    with pytest.raises(agent_runs.Refused, match="pr-chain did not declare agents:unattended"):
        _check(approval="trust_all")


def test_no_agents_grant():
    with pytest.raises(agent_runs.Refused, match="did not declare agents"):
        agent_runs.check_request("x", (), {"brief": "go", "folder": "/tmp"})


@pytest.mark.parametrize("body", [
    {"secrets": ["OTHER"]},
    {"secrets": ["GH"]},  # no tools list means every tool, a shell included
    {"secrets": ["GH"], "tools": ["file-read", "terminal"]},
    {"env": {"GITHUB_TOKEN": "x"}},
    {"env": {"HOME": "/x"}},
    {"env": {"KOLLAB_X": "1"}},
    {"env": {"DYLD_INSERT_LIBRARIES": "1"}},
    {"brief": ""},
    {"timeout_s": 0},
    {"max_tokens": True},
])
def test_refused_requests(body):
    with pytest.raises(agent_runs.Refused):
        _check(**body)


def test_environment_is_an_allowlist(tmp_path):
    base = {"PATH": "/bin", "LC_ALL": "C", "SSH_AUTH_SOCK": "/s", "OPENAI_API_KEY": "k", "HOME": "/me", "KOLLAB_NO_KEYRING": "1"}
    env = agent_runs.run_environment(base, tool_home=tmp_path, extra={"GH_CONFIG_DIR": "/e"}, secrets={"GH": "t"})
    assert "SSH_AUTH_SOCK" not in env and "OPENAI_API_KEY" not in env
    assert (env["HOME"], env["KOLLAB_PLUGIN_TOOL_HOME"]) == ("/me", str(tmp_path))
    assert env["KOLLAB_NO_KEYRING"] == "1"
    assert (env["PATH"], env["GH_CONFIG_DIR"], env["GH"]) == ("/bin", "/e", "t")
