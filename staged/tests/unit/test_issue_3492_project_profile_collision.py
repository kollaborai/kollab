"""A stale window must not replace a project-only profile."""

import json

import pytest

from kollabor_ai.profile_manager import LLMProfile, ProfileManager


@pytest.fixture
def project(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    folder = tmp_path / "project"
    (folder / ".kollab").mkdir(parents=True)
    path = folder / ".kollab" / "config.json"
    path.write_text(json.dumps({"kollabor": {"llm": {"profiles": {
        "seed": {"provider": "openai", "model": "seed-model"}
    }}}}))
    monkeypatch.chdir(folder)
    first = ProfileManager(config={}, local_folder=folder)
    second = ProfileManager(config={}, local_folder=folder)
    # A project-only entry can be saved independently of the shared config.
    data = json.loads(path.read_text())
    data["kollabor"]["llm"]["profiles"]["local"] = {
        "provider": "openai", "model": "other-window"
    }
    path.write_text(json.dumps(data))
    return first, second, path, home / ".kollab" / "config.json"


@pytest.mark.parametrize("operation", ["create", "add", "duplicate"])
def test_new_profile_does_not_replace_project_entry(project, operation):
    first, _, path, global_path = project
    if operation == "create":
        assert first.create_profile("local", provider="openai", model="first-window", save_to_config=True) is None
    elif operation == "add":
        profile = LLMProfile(name="local", provider="openai", model="first-window")
        assert not first.add_profile(profile, save_to_config=True)
    else:
        with pytest.raises(RuntimeError):
            first.duplicate_profile("seed", "local")
    assert json.loads(path.read_text())["kollabor"]["llm"]["profiles"]["local"]["model"] == "other-window"
    if global_path.exists():
        assert "local" not in json.loads(global_path.read_text()).get("kollabor", {}).get("llm", {}).get("profiles", {})
    assert first.get_profile("local") is None


def test_saved_names_include_project_changes_without_reloading(project):
    first, _, _, _ = project
    assert "local" in first.saved_profile_names()
    assert first.get_profile("local") is None


def test_edit_existing_project_profile_still_saves(project):
    _, _, path, _ = project
    manager = ProfileManager(config={}, local_folder=path.parent.parent)
    profile = manager.get_profile("local")
    profile.model = "edited"
    assert manager.save_profile_values_to_config(profile)
    assert json.loads(path.read_text())["kollabor"]["llm"]["profiles"]["local"]["model"] == "edited"


def test_rename_does_not_replace_project_profile_added_by_another_manager(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    folder = tmp_path / "project"
    (folder / ".kollab").mkdir(parents=True)
    path = folder / ".kollab" / "config.json"
    path.write_text(json.dumps({"kollabor": {"llm": {"profiles": {
        "seed": {"provider": "openai", "model": "seed-model"}
    }}}}))
    monkeypatch.chdir(folder)

    stale = ProfileManager(config={}, local_folder=folder)
    writer = ProfileManager(config={}, local_folder=folder)
    assert writer.create_profile(
        "local", provider="openai", model="other-window", save_to_config=True
    )

    assert not stale.update_profile(
        "seed", new_name="local", model="first-window", save_to_config=True
    )
    profiles = json.loads(path.read_text())["kollabor"]["llm"]["profiles"]
    assert profiles["local"]["model"] == "other-window"
    assert stale.get_profile("seed").model == "seed-model"
    assert stale.get_profile("local") is None
