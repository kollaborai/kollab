from types import SimpleNamespace

from kollabor.daemon import restart_command, restart_profile_options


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

    current = restart_profile_options(
        SimpleNamespace(
            get_active_profile=lambda: SimpleNamespace(
                name="openai-oauth",
                model="gpt-6-luna",
                effort="high",
                get_model=lambda: "gpt-6-luna",
                get_effort=lambda: "high",
            )
        )
    )
    command = restart_command(argv, **current)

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


def test_restart_without_profile_manager_keeps_original_launch_options(monkeypatch):
    from kollabor import binary

    monkeypatch.setattr(binary, "kollab_argv", lambda: ["kollab"])
    assert restart_profile_options(None) == {}
    assert restart_command(["kollab", "--detached", "--llm", "default"]) == [
        "kollab",
        "--detached",
        "--llm",
        "default",
    ]
