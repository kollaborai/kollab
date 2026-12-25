"""`kollab plugin secret` saves a granted secret and refuses any other name (#2357)."""

import io
import json

import pytest

from kollabor_ai.profile_manager import _keyring_get, _keyring_set
from kollabor_plugins.cli import main
from kollabor_plugins.context import PluginContext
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
    assert _keyring_get("\x1fplugin:demo:DEMO_TOKEN") == "test-value-not-real"
    assert "test-value-not-real" not in capsys.readouterr().out


def test_refuses_a_name_the_plugin_was_not_granted(tmp_path, monkeypatch):
    _install(tmp_path, monkeypatch)
    monkeypatch.setattr("sys.stdin", io.StringIO("x\n"))
    with pytest.raises(ValueError, match="not granted"):
        main(["secret", "demo", "OTHER_TOKEN"])
    assert _keyring_get("\x1fplugin:demo:OTHER_TOKEN") is None


def test_a_plugin_secret_never_touches_a_credential_of_the_same_name(tmp_path, monkeypatch):
    _install(tmp_path, monkeypatch)
    assert _keyring_set("DEMO_TOKEN", "a-model-key")
    monkeypatch.setattr("sys.stdin", io.StringIO("plugin-value\n"))
    assert main(["secret", "demo", "DEMO_TOKEN"]) == 0
    assert _keyring_get("DEMO_TOKEN") == "a-model-key"
    context = PluginContext("demo", tmp_path, tmp_path, {}, grants=("secret:DEMO_TOKEN",))
    assert context.secrets.get("DEMO_TOKEN") == "plugin-value"


def test_a_closed_vault_refuses_the_write(tmp_path, monkeypatch):
    _install(tmp_path, monkeypatch)
    monkeypatch.setattr("kollabor_ai.profile_manager._vault_op", lambda *a, **k: (None, True))
    monkeypatch.setattr("sys.stdin", io.StringIO("x\n"))
    with pytest.raises(ValueError, match="cannot be opened"):
        main(["secret", "demo", "DEMO_TOKEN"])


def test_a_profile_named_like_a_plugin_slot_stays_apart(tmp_path, monkeypatch):
    _install(tmp_path, monkeypatch)
    assert _keyring_set("plugin:demo:DEMO_TOKEN", "a-model-key")
    context = PluginContext("demo", tmp_path, tmp_path, {}, grants=("secret:DEMO_TOKEN",))
    assert context.secrets.get("DEMO_TOKEN") is None


def test_a_profile_name_with_control_characters_is_not_loaded(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    from kollabor_ai.profile_manager import ProfileManager

    manager = ProfileManager.__new__(ProfileManager)
    manager.DEFAULT_PROFILES, manager._profiles = {}, {}
    manager._read_profiles_from_file = lambda: ({"\x1fplugin:demo:DEMO_TOKEN": {}}, None, None)
    try:
        manager._load_profiles()
    except AttributeError:
        pass  # later steps need a full manager; the name check has already run
    assert manager._invalid_profile_errors and not manager._profiles


def test_create_and_rename_refuse_control_characters():
    from kollabor_ai.profile_manager import ProfileManager

    manager = ProfileManager.__new__(ProfileManager)
    manager._profiles = {}
    assert manager.create_profile("\x1fplugin:demo:T", provider="openai", model="m") is None
    assert manager.update_profile("anything", new_name="\x1fplugin:demo:T") is False


def test_a_value_typed_as_an_argument_is_never_echoed(capsys):
    with pytest.raises(ValueError) as refused:
        main(["secret", "demo", "DEMO_TOKEN", "example-sensitive-value"])
    seen = str(refused.value) + "".join(capsys.readouterr())
    assert "example-sensitive-value" not in seen
