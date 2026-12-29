from types import SimpleNamespace

from kollabor.daemon import restart_command


def test_restart_of_a_harness_agent_carries_no_model_or_effort_flags(monkeypatch):
    # application.py refuses --model/--effort for an ACP profile, so a restart that added them would not start (#2312)
    from kollabor import binary

    monkeypatch.setattr(binary, "kollab_argv", lambda: ["kollab"])
    argv = ["kollab", "--detached", "--as", "lapis", "--llm", "claude-code", "--model", "x", "--effort", "high"]
    harness = SimpleNamespace(name="claude-code", provider="acp", model="opus-x", effort="max")
    assert restart_command(argv, harness) == ["kollab", "--detached", "--as", "lapis", "--llm", "claude-code"]
