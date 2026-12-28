import json

import pytest

import kollabor_ai.profile_manager as module
from kollabor_ai.profile_manager import _KEYRING_MIGRATION_TRIED, LLMProfile, ProfileManager


@pytest.fixture
def world(tmp_path, monkeypatch):
    home = tmp_path / "home"
    project = tmp_path / "project"
    home.mkdir()
    (project / ".kollab").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    monkeypatch.delenv("KOLLAB_KEY_ENCRYPTION_PASSWORD", raising=False)
    monkeypatch.chdir(project)
    local = project / ".kollab" / "config.json"
    local.write_text(
        json.dumps(
            {
                "other": {"keep": True},
                "kollabor": {"llm": {"profiles": {"seed": {"provider": "openai", "model": "seed"}}}},
            }
        )
    )
    _KEYRING_MIGRATION_TRIED.clear()
    manager = ProfileManager()
    profile = LLMProfile.from_dict("team", {"provider": "openai", "model": "test", "api_key": "example-key"})
    assert manager.save_profile_values_to_config(profile)
    manager = ProfileManager()
    yield manager, local, home
    _KEYRING_MIGRATION_TRIED.clear()


def test_delete_removes_project_and_global_profile_and_secrets(world):
    manager, local, home = world
    assert manager.get_profile("team").get_api_key() == "example-key"
    scoped = module._project_secret_name("team", local)
    assert module._keyring_get(scoped) == "example-key"
    assert manager.delete_profile("team")
    data = json.loads(local.read_text())
    assert data["other"] == {"keep": True}
    assert "team" not in data["kollabor"]["llm"]["profiles"]
    assert "team" not in json.loads((home / ".kollab" / "config.json").read_text())["kollabor"]["llm"]["profiles"]
    assert module._keyring_get(scoped) is None
    assert module._keyring_get("team") is None
    assert ProfileManager().get_profile("team") is None


def test_delete_reports_project_write_failure(world, monkeypatch):
    manager, local, _ = world
    original = module.write_text_atomic

    def fail_local(path, contents):
        if path == local:
            raise OSError("write failed")
        return original(path, contents)

    monkeypatch.setattr(module, "write_text_atomic", fail_local)
    assert not manager.delete_profile("team")
    assert manager.get_profile("team") is not None


def test_rename_removes_old_profile_after_reload(world):
    manager, local, _ = world
    assert manager.update_profile("team", new_name="renamed", save_to_config=True)
    reloaded = ProfileManager()
    assert reloaded.get_profile("team") is None
    assert reloaded.get_profile("renamed").get_api_key() == "example-key"
    assert "team" not in json.loads(local.read_text())["kollabor"]["llm"]["profiles"]
