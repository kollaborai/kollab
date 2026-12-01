"""Development runtime state and credential namespace isolation (#1447)."""


from kollabor_ai.providers.security import APIKeyManager
from kollabor_config.config_utils import get_config_directory, get_local_config_directory


def test_dev_runtime_uses_separate_global_and_project_state(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.chdir(project)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("KOLLAB_RUNTIME_CHANNEL", "dev")

    assert get_config_directory() == tmp_path / "home" / ".kollab-dev"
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
