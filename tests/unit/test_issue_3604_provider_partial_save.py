"""A provider is saved, the project folder keeps its older copy, and Kollab knows which file that is (#3604)."""

import json
import logging
import os
import sys

import pytest

from kollabor_ai.profile_manager import ProfileManager
from kollabor_config.config_utils import get_global_config_path, get_local_config_path


def settings(**models):
    profiles = {
        name: {"provider": "custom", "model": model, "base_url": "http://127.0.0.1:9/v1"}
        for name, model in models.items()
    }
    return json.dumps({"kollabor": {"llm": {"profiles": profiles}}})


def model_in(path, name="team"):
    return json.loads(path.read_text(encoding="utf-8"))["kollabor"]["llm"]["profiles"][name]["model"]


@pytest.fixture
def files(tmp_path, monkeypatch):
    """The person's own settings and the folder's, in a scratch home. Both hold the provider `team`."""
    home, project = tmp_path / "home", tmp_path / "project"
    home.mkdir()
    project.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.chdir(project)
    own, folder = get_global_config_path(), get_local_config_path()
    assert own.is_relative_to(tmp_path) and folder.is_relative_to(project)
    for path in (own, folder):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(settings(team="one"), encoding="utf-8")
    yield own, folder
    folder.parent.chmod(0o755)


def refuse(folder, monkeypatch, way):
    if way == "write":
        from kollabor_ai import profile_manager

        real = profile_manager.write_text_atomic

        def write(path, text):
            if path == folder:
                raise PermissionError(13, "Permission denied", str(path))
            real(path, text)

        monkeypatch.setattr(profile_manager, "write_text_atomic", write)
        return
    if sys.platform == "win32" or os.geteuid() == 0:
        pytest.skip("this account may write to every folder")
    if way == "read-only folder with a lock file":
        folder.with_name(f"{folder.name}.lock").touch()
    folder.parent.chmod(0o555)


WAYS = ["write", "read-only folder", "read-only folder with a lock file"]


@pytest.mark.parametrize("way", WAYS)
def test_the_change_is_saved_and_the_older_file_is_named(files, monkeypatch, caplog, way):
    own, folder = files
    manager = ProfileManager()
    refuse(folder, monkeypatch, way)

    with caplog.at_level(logging.WARNING):
        assert manager.update_profile("team", model="two", save_to_config=True)

    assert (model_in(own), model_in(folder)) == ("two", "one")
    assert manager.folder_kept_old == folder
    assert any(str(folder) in record.getMessage() for record in caplog.records)
    assert ProfileManager().get_profile("team").model == "one"  # what the next agent in this folder runs on


@pytest.mark.parametrize("way", WAYS)
def test_a_folder_without_this_provider_is_a_plain_success(files, monkeypatch, way):
    own, folder = files
    folder.write_text(settings(other="one"), encoding="utf-8")
    manager = ProfileManager()
    refuse(folder, monkeypatch, way)

    assert manager.update_profile("team", model="two", save_to_config=True)
    assert model_in(own) == "two"
    assert manager.folder_kept_old is None


def test_a_later_save_that_works_forgets_the_file(files):
    own, folder = files
    manager = ProfileManager()
    manager.folder_kept_old = folder

    assert manager.update_profile("team", model="two", save_to_config=True)
    assert (model_in(own), model_in(folder)) == ("two", "two")
    assert manager.folder_kept_old is None


def test_the_persons_own_settings_must_still_be_writable(files, monkeypatch):
    own, folder = files
    manager = ProfileManager()
    from kollabor_ai import profile_manager

    def write(path, text):
        raise PermissionError(13, "Permission denied", str(path))

    monkeypatch.setattr(profile_manager, "write_text_atomic", write)
    assert not manager.update_profile("team", model="two", save_to_config=True)
    assert manager.folder_kept_old is None
    assert manager.get_profile("team").model == "one"
