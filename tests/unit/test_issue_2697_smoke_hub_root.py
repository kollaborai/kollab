"""Windows smoke readers use the same runtime channel as the launched source CLI."""

from pathlib import Path
from types import SimpleNamespace

from kollabor_config import hub_paths
from scripts import windows_halt_smoke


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
