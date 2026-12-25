"""An in-place restart of an ACP-profile agent must start again (#2650).

Startup refuses --model/--effort for an ACP profile, because the harness owns
those settings, so the restart command must not add them for one.
"""

from types import SimpleNamespace

from kollabor.daemon import restart_command


def _argv(monkeypatch):
    monkeypatch.setattr("kollabor.binary.kollab_argv", lambda: ["kollab"])
    return [
        "kollab", "--detached", "--as", "koordinator", "--agent", "koordinator",
        "--llm", "codex-cli", "--model", "gpt-6.1-terra", "--effort", "medium",
    ]


def test_acp_profile_restart_keeps_llm_and_drops_model_and_effort(monkeypatch):
    profile = SimpleNamespace(
        name="codex-cli", provider="acp", model="gpt-6.1-terra", effort="medium"
    )
    command = restart_command(_argv(monkeypatch), profile)
    assert command == [
        "kollab", "--detached", "--as", "koordinator", "--agent", "koordinator",
        "--llm", "codex-cli",
    ]


def test_native_profile_restart_still_carries_model_and_effort(monkeypatch):
    profile = SimpleNamespace(
        name="openai-oauth", provider="openai_responses", model="gpt-5.6-luna", effort="high"
    )
    command = restart_command(_argv(monkeypatch), profile)
    assert command[-6:] == [
        "--llm", "openai-oauth", "--model", "gpt-5.6-luna", "--effort", "high",
    ]
