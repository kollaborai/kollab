from types import SimpleNamespace

from kollabor.daemon import restart_command


def test_restart_command_uses_the_current_profile_model_and_effort(monkeypatch):
    from kollabor import binary

    monkeypatch.setattr(binary, "kollab_argv", lambda: ["kollab"])
    argv = [
        "kollab",
        "--detached",
        "--as",
        "coordinator",
        "--llm",
        "default",
        "--model",
        "claude-opus-5",
        "--effort",
        "medium",
    ]

    current = SimpleNamespace(name="openai-oauth", model="gpt-6-luna", effort="high")
    command = restart_command(argv, current)

    assert command == [
        "kollab",
        "--detached",
        "--as",
        "coordinator",
        "--llm",
        "openai-oauth",
        "--model",
        "gpt-6-luna",
        "--effort",
        "high",
    ]


def test_restart_without_active_profile_keeps_original_launch_options(monkeypatch):
    from kollabor import binary

    monkeypatch.setattr(binary, "kollab_argv", lambda: ["kollab"])
    assert restart_command(["kollab", "--detached", "--llm", "default"], None) == [
        "kollab",
        "--detached",
        "--llm",
        "default",
    ]
