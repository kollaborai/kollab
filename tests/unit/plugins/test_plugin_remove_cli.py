"""Removing an installed plugin preserves data unless separately confirmed."""

import json

import pytest

from kollabor_plugins import cli


def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    home = tmp_path / ".kollab"
    root = home / "plugins" / "hello"
    root.mkdir(parents=True)
    (root / "kollab-plugin.json").write_text(json.dumps({"id": "hello", "name": "Hello", "services": {}}))
    data = home / "plugin-data" / "hello"
    data.mkdir(parents=True)
    (data / "values.json").write_text('{"important":true}')
    (home / "plugins.json").write_text(json.dumps({"plugins": {"hello": {"enabled": False}}, "dev": {}}))
    return home, root, data


def test_remove_retains_data(tmp_path, monkeypatch):
    home, root, data = setup(tmp_path, monkeypatch)
    monkeypatch.setattr("builtins.input", lambda prompt: "yes")
    assert cli.main(["remove", "hello"]) == 0
    assert not root.exists()
    assert (data / "values.json").exists()
    assert "hello" not in json.loads((home / "plugins.json").read_text())["plugins"]


def test_purge_needs_second_confirmation(tmp_path, monkeypatch):
    home, root, data = setup(tmp_path, monkeypatch)
    answers = iter(["yes", "no"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    assert cli.main(["remove", "hello", "--purge"]) == 1
    assert root.exists() and data.exists()
    assert "hello" in json.loads((home / "plugins.json").read_text())["plugins"]


def test_purge_deletes_data_when_confirmed(tmp_path, monkeypatch):
    _, root, data = setup(tmp_path, monkeypatch)
    monkeypatch.setattr("builtins.input", lambda prompt: "yes")
    assert cli.main(["remove", "hello", "--purge"]) == 0
    assert not root.exists() and not data.exists()


def test_remove_requires_terminal(tmp_path, monkeypatch):
    _, root, data = setup(tmp_path, monkeypatch)
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: False)
    with pytest.raises(ValueError, match="interactive"):
        cli.main(["remove", "hello"])
    assert root.exists() and data.exists()


@pytest.mark.parametrize("command",[
    ["disable","hello"], ["remove","hello","--purge"],
])
@pytest.mark.parametrize("lifetime",["cancelled","closed","launch_pending"])
def test_cli_blocks_destructive_lifecycle_until_retained_identity_exits(tmp_path,monkeypatch,command,lifetime):
    import psutil
    from kollabor_config import plugin_runs
    home,root,data=setup(tmp_path,monkeypatch)
    # Existing plugin must stay enabled and data intact while the retained daemon lives.
    registry=home/"plugins.json"
    registry.write_text(json.dumps({"plugins":{"hello":{"enabled":True}},"dev":{}}))
    p=data/"run"/"runs.json"
    row={"run_id":"r","status":"cancelled" if lifetime=="cancelled" else "done",
         "allow_resume":True,"pid":123,"started_at":4,"spawning":False,
         "launch_pending":lifetime=="launch_pending"}
    plugin_runs.add_row(p,row)
    alive=True
    class Process:
        def __init__(self,pid):
            if not alive: raise psutil.NoSuchProcess(pid)
        def is_running(self): return True
        def create_time(self): return 4
        def status(self): return "sleeping"
    monkeypatch.setattr(psutil,"Process",Process)
    monkeypatch.setattr("builtins.input",lambda prompt:"yes")
    with pytest.raises(ValueError,match="confirmed exit"):
        cli.main(command)
    assert root.exists() and (data/"values.json").exists()
    assert json.loads(registry.read_text())["plugins"]["hello"]["enabled"] is True
    alive=False
    if lifetime=="launch_pending":
        with pytest.raises(ValueError,match="confirmed exit"):
            cli.main(command)
        plugin_runs.finish_launch(p,"r")
    assert cli.main(command)==0
    if command[0]=="disable":
        assert root.exists() and not json.loads(registry.read_text())["plugins"]["hello"]["enabled"]
    else:
        assert not root.exists() and not data.exists()
