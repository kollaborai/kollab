"""`kollab plugin secret` saves a granted secret and refuses any other name (#2357)."""

import io
import json

import pytest
from kollabor_ai.profile_manager import _keyring_get
from kollabor_plugins.cli import main
from kollabor_plugins.packages import files_sha256


def _install(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    home = tmp_path / ".kollab"
    root = home / "plugins" / "demo"
    root.mkdir(parents=True)
    (root / "kollab-plugin.json").write_text(json.dumps({"id": "demo"}))
    record = {"enabled": True, "enabled_path": "/bin", "granted": ["secret:DEMO_TOKEN"],
              "files_sha256": files_sha256(root)}
    (home / "plugins.json").write_text(json.dumps({"plugins": {"demo": record}, "dev": {}}))


def test_saves_from_stdin_without_echo(tmp_path, monkeypatch, capsys):
    _install(tmp_path, monkeypatch)
    monkeypatch.setattr("sys.stdin", io.StringIO("test-value-not-real\n"))
    assert main(["secret", "demo", "DEMO_TOKEN"]) == 0
    assert _keyring_get("DEMO_TOKEN") == "test-value-not-real"
    assert "test-value-not-real" not in capsys.readouterr().out


def test_refuses_a_name_the_plugin_was_not_granted(tmp_path, monkeypatch):
    _install(tmp_path, monkeypatch)
    monkeypatch.setattr("sys.stdin", io.StringIO("x\n"))
    with pytest.raises(ValueError, match="not granted"):
        main(["secret", "demo", "OTHER_TOKEN"])
    assert _keyring_get("OTHER_TOKEN") is None


def test_never_replaces_a_stored_credential_without_being_told(tmp_path, monkeypatch):
    _install(tmp_path, monkeypatch)
    monkeypatch.setattr("sys.stdin", io.StringIO("first\n"))
    assert main(["secret", "demo", "DEMO_TOKEN"]) == 0
    monkeypatch.setattr("sys.stdin", io.StringIO("second\n"))
    with pytest.raises(ValueError, match="--replace"):
        main(["secret", "demo", "DEMO_TOKEN"])
    assert _keyring_get("DEMO_TOKEN") == "first"
    monkeypatch.setattr("sys.stdin", io.StringIO("second\n"))
    assert main(["secret", "demo", "DEMO_TOKEN", "--replace"]) == 0
    assert _keyring_get("DEMO_TOKEN") == "second"


def test_a_model_profile_name_is_refused_even_with_replace(tmp_path, monkeypatch):
    _install(tmp_path, monkeypatch)
    config = {"kollabor": {"llm": {"profiles": {"demo_token": {}}}}}
    (tmp_path / ".kollab" / "config.json").write_text(json.dumps(config))
    monkeypatch.setattr("sys.stdin", io.StringIO("x\n"))
    with pytest.raises(ValueError, match="model profile"):
        main(["secret", "demo", "DEMO_TOKEN", "--replace"])


def test_a_closed_vault_refuses_the_write(tmp_path, monkeypatch):
    _install(tmp_path, monkeypatch)
    monkeypatch.setattr("kollabor_ai.profile_manager._vault_op", lambda *a, **k: (None, True))
    monkeypatch.setattr("sys.stdin", io.StringIO("x\n"))
    with pytest.raises(ValueError, match="cannot be opened"):
        main(["secret", "demo", "DEMO_TOKEN"])


def test_a_name_a_profile_references_is_refused(tmp_path, monkeypatch):
    _install(tmp_path, monkeypatch)
    config = {"kollabor": {"llm": {"profiles": {"other": {"api_key": "secret:keyring:DEMO_TOKEN"}}}}}
    (tmp_path / ".kollab" / "config.json").write_text(json.dumps(config))
    monkeypatch.setattr("sys.stdin", io.StringIO("x\n"))
    with pytest.raises(ValueError, match="model profile"):
        main(["secret", "demo", "DEMO_TOKEN", "--replace"])
