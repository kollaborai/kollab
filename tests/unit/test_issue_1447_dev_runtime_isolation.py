"""Development runtime state and credential namespace isolation (#1447)."""

import os
import subprocess
import sys
from pathlib import Path

from kollabor_ai.providers.security import APIKeyManager
from kollabor_config.config_utils import get_config_directory, get_local_config_directory


def test_dev_runtime_uses_separate_global_and_project_state(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.chdir(project)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("KOLLAB_RUNTIME_CHANNEL", "dev")

    assert get_config_directory() == tmp_path / "home" / ".kollab-dev" / ".kollab"
    assert get_local_config_directory() == project / ".kollab-dev"


def test_stable_runtime_keeps_existing_state_defaults(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.chdir(project)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("KOLLAB_RUNTIME_CHANNEL", raising=False)

    assert get_config_directory() == tmp_path / "home" / ".kollab"
    assert get_local_config_directory() == project / ".kollab"


def test_dev_runtime_uses_separate_keyring_identity(monkeypatch):
    monkeypatch.setenv("KOLLAB_RUNTIME_CHANNEL", "dev")

    assert APIKeyManager.service_name() == "kollab-dev"


def test_importing_cli_does_not_select_dev_runtime(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    env = os.environ.copy()
    env.update({"HOME": str(home), "USERPROFILE": str(home), "KOLLAB_NO_KEYRING": "1"})
    env.pop("KOLLAB_RUNTIME_CHANNEL", None)
    env.pop("KOLLAB_RUNTIME_ENV_PREPARED", None)
    root = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import os, sys; import kollabor_cli_main; "
            "assert os.environ.get('KOLLAB_RUNTIME_CHANNEL') is None; "
            "assert os.environ['HOME'] == sys.argv[1]",
            str(home),
        ],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    assert not (home / ".kollab-dev").exists()


def test_dev_relay_dispatch_uses_isolated_state(tmp_path, monkeypatch):
    import kollabor_cli_main
    from plugins.hub import relay_selfhost
    from plugins.hub.dns.discovery import normalize_target

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("KOLLAB_RUNTIME_CHANNEL", "dev")
    monkeypatch.setattr(
        sys,
        "argv",
        ["kollab", "relay", "serve", "--domain", "example.test"],
    )
    monkeypatch.setattr(
        relay_selfhost,
        "main",
        lambda _args: relay_selfhost.default_state_dir(normalize_target("example.test")),
    )

    state_dir = kollabor_cli_main.cli_main()

    assert state_dir.is_relative_to(
        tmp_path / "home" / ".kollab-dev" / ".kollab" / "relay"
    )


def test_unit_tests_start_with_stable_runtime_channel():
    assert os.environ.get("KOLLAB_RUNTIME_CHANNEL") == "stable"
