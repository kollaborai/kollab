"""Windows smoke readers use the same runtime channel as the launched source CLI."""

import os
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from kollabor_config import hub_paths
from scripts import windows_halt_smoke
from scripts import windows_relay_halt_smoke as relay_smoke


def test_smoke_environment_uses_source_runtime_hub_socket_root(monkeypatch, tmp_path):
    import kollabor_cli_main

    home = tmp_path / "home"
    monkeypatch.setattr(kollabor_cli_main, "package_dir", Path(__file__).resolve().parents[2])
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setattr(hub_paths, "os", SimpleNamespace(name="nt"))
    monkeypatch.delenv("KOLLAB_RUNTIME_CHANNEL", raising=False)

    env = windows_halt_smoke.smoke_env(HOME=str(home), USERPROFILE=str(home))

    assert env["KOLLAB_RUNTIME_CHANNEL"] == "dev"
    monkeypatch.setenv("KOLLAB_RUNTIME_CHANNEL", env["KOLLAB_RUNTIME_CHANNEL"])
    assert hub_paths.hub_socket_root() == home / ".kollab-dev" / ".kollab" / "hub-sockets"


def test_upgrade_presence_timeout_diagnostics_show_channel_records_and_socket_roots(
    monkeypatch, tmp_path
):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    home = tmp_path / "home"
    presence = home / ".kollab-dev" / ".kollab" / "projects" / "project" / "hub" / "presence"
    presence.mkdir(parents=True)
    (presence / "agent.json").write_text(
        '{"identity":"ruby","socket_path":"C:/Users/test/.kollab-dev/.kollab/hub-sockets/ruby.sock"}',
        encoding="utf-8",
    )
    stable_root = home / ".kollab" / "hub-sockets"
    dev_root = home / ".kollab-dev" / ".kollab" / "hub-sockets"
    monkeypatch.setenv("KOLLAB_RUNTIME_CHANNEL", "dev")

    from windows_project_upgrade_smoke import hub_presence_diagnostics

    diagnostic = hub_presence_diagnostics(home)

    assert "KOLLAB_RUNTIME_CHANNEL=dev" in diagnostic
    assert "ruby.sock" in diagnostic
    assert str(stable_root) in diagnostic
    assert str(dev_root) in diagnostic


def test_upgrade_presence_lookup_uses_agent_channel_and_restores_previous(monkeypatch):
    monkeypatch.setenv("KOLLAB_RUNTIME_CHANNEL", "stable")
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))

    from windows_project_upgrade_smoke import lookup_agent_presence

    class Directory:
        # LocalAgentDirectory fixes its config and socket roots when it is built.
        def __init__(self):
            assert __import__("os").environ["KOLLAB_RUNTIME_CHANNEL"] == "dev"

        def agents(self, project):
            assert project == Path("workspace")
            assert __import__("os").environ["KOLLAB_RUNTIME_CHANNEL"] == "dev"
            return ["agent"]

    assert lookup_agent_presence(Directory, Path("workspace"), "dev") == ["agent"]
    assert __import__("os").environ["KOLLAB_RUNTIME_CHANNEL"] == "stable"


def test_state_directory_matches_launched_runtime_channel(tmp_path: Path) -> None:
    assert windows_halt_smoke.kollab_state_dir(tmp_path, "dev") == (
        tmp_path / ".kollab-dev" / ".kollab"
    )
    assert windows_halt_smoke.kollab_state_dir(tmp_path, "stable") == (
        tmp_path / ".kollab"
    )


def test_relay_waiter_records_follow_runtime_channel(tmp_path: Path) -> None:
    state_dir = tmp_path / ".kollab-dev" / ".kollab"
    record = state_dir / "hub" / "presence" / "halted-123.json"
    record.parent.mkdir(parents=True)
    record.write_text("{}", encoding="utf-8")

    assert relay_smoke.waiter_records(tmp_path, "dev") == [record]


def test_relay_folder_socket_finds_dev_channel_presence(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    record = tmp_path / ".kollab-dev" / ".kollab" / "hub" / "presence" / "agent.json"
    record.parent.mkdir(parents=True)
    record.write_text(
        '{"pid": ' + str(os.getpid()) + ', "project": "' + str(project) + '", '
        '"socket_path": "live.sock"}',
        encoding="utf-8",
    )

    with patch.object(relay_smoke, "socket_answers", return_value=True):
        assert relay_smoke.folder_socket(tmp_path, project, "dev") == "live.sock"


def test_upgrade_presence_lookup_restores_channel_when_lookup_raises(monkeypatch):
    import os

    monkeypatch.delenv("KOLLAB_RUNTIME_CHANNEL", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))

    from windows_project_upgrade_smoke import lookup_agent_presence

    class Directory:
        def agents(self, _project):
            assert os.environ["KOLLAB_RUNTIME_CHANNEL"] == "dev"
            raise RuntimeError("directory failed")

    try:
        lookup_agent_presence(Directory, Path("workspace"), "dev")
    except RuntimeError as error:
        assert str(error) == "directory failed"
    else:
        raise AssertionError("lookup should propagate its exception")
    assert "KOLLAB_RUNTIME_CHANNEL" not in os.environ


def test_upgrade_smoke_environment_setup_restores_parent_runtime_channel(monkeypatch):
    import os

    monkeypatch.setenv("KOLLAB_RUNTIME_CHANNEL", "stable")
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))

    from windows_project_upgrade_smoke import setup_smoke_environment

    # setup_smoke_environment replaces the whole environment, as the smoke process needs;
    # patch.dict puts this test process's environment back afterwards (PATH included).
    with patch.dict(os.environ):
        setup_smoke_environment({"KOLLAB_RUNTIME_CHANNEL": "dev", "SMOKE_MARKER": "yes"})

        assert os.environ["KOLLAB_RUNTIME_CHANNEL"] == "stable"
        assert os.environ["SMOKE_MARKER"] == "yes"


def test_upgrade_config_loader_layers_project_state_only_on_stable_channel(
    monkeypatch, tmp_path
):
    import json

    from kollabor_config.config_utils import encode_project_path
    from kollabor_config.loader import ConfigLoader
    from kollabor_config.manager import ConfigManager

    home = tmp_path / "home"
    project = tmp_path / "workspace"
    home.mkdir()
    project.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.chdir(project)
    global_config = home / ".kollab" / "config.json"
    global_config.parent.mkdir()
    global_config.write_text(json.dumps({"global_probe": "stable global config"}))
    project_config = (
        global_config.parent / "projects" / encode_project_path(project) / "config.json"
    )
    project_config.parent.mkdir(parents=True)
    project_config.parent.chmod(0o700)
    project_config.write_text(json.dumps({"upgrade_probe": "saved project config"}))

    monkeypatch.setenv("KOLLAB_RUNTIME_CHANNEL", "stable")
    monkeypatch.setenv("KOLLAB_PROJECT_DATA_PROJECT", str(project))
    monkeypatch.setenv("KOLLAB_PROJECT_DATA_DIR", str(project_config.parent))
    stable = ConfigLoader(ConfigManager(global_config), fast_mode=True)
    assert stable._load_user_config_with_fallback()["upgrade_probe"] == "saved project config"

    monkeypatch.delenv("KOLLAB_PROJECT_DATA_PROJECT")
    monkeypatch.delenv("KOLLAB_PROJECT_DATA_DIR")
    monkeypatch.setenv("KOLLAB_RUNTIME_CHANNEL", "dev")
    dev = ConfigLoader(ConfigManager(global_config), fast_mode=True)
    assert "upgrade_probe" not in dev._load_user_config_with_fallback()


def test_relay_watchdog_prints_every_thread_stack_then_interrupts(tmp_path: Path) -> None:
    fired = threading.Event()
    stacks = tmp_path / "stacks.txt"
    with stacks.open("w") as out:
        timer = relay_smoke.arm_watchdog(0.05, interrupt=fired.set, out=out)
        assert fired.wait(5)
        timer.join(5)
    text = stacks.read_text()
    assert "still running after" in text
    assert "test_relay_watchdog_prints_every_thread_stack_then_interrupts" in text


def test_engine_smoke_state_follows_the_launched_channel(monkeypatch, tmp_path: Path) -> None:
    import kollabor_cli_main
    from scripts import engine_smoke

    monkeypatch.setattr(kollabor_cli_main, "_should_use_dev_runtime", lambda: True)
    assert engine_smoke._state_dir(tmp_path) == tmp_path / ".kollab-dev" / ".kollab"
    assert engine_smoke._engine_env(str(tmp_path))["KOLLAB_RUNTIME_CHANNEL"] == "dev"

    monkeypatch.setattr(kollabor_cli_main, "_should_use_dev_runtime", lambda: False)
    assert engine_smoke._state_dir(tmp_path) == tmp_path / ".kollab"
    assert engine_smoke._engine_env(str(tmp_path))["KOLLAB_RUNTIME_CHANNEL"] == "stable"


def test_engine_smoke_counts_dev_channel_daemons_as_its_own(monkeypatch, tmp_path: Path) -> None:
    from scripts import engine_smoke

    home = str(tmp_path)
    dev_home = str(tmp_path / ".kollab-dev")

    class Proc:
        def __init__(self, pid: int, env: dict[str, str]) -> None:
            self.pid = pid
            self._env = env

        def environ(self) -> dict[str, str]:
            return self._env

    processes = [
        Proc(11, {"HOME": dev_home, "USERPROFILE": dev_home, "KOLLAB_RUNTIME_ORIGINAL_HOME": home}),
        Proc(12, {"HOME": "elsewhere", "USERPROFILE": "elsewhere"}),
    ]
    monkeypatch.setattr(engine_smoke.psutil, "process_iter", lambda: processes)
    assert engine_smoke._homed_pids(home, set()) == [11]
