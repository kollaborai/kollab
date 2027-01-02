import json
from pathlib import Path

import kollabor_ai.profile_manager as profile_module
from kollabor_ai.profile_manager import ProfileManager


def test_failed_folder_write_keeps_folder_and_removes_global(monkeypatch, tmp_path):
    global_path = tmp_path / "global.json"
    local_path = tmp_path / "local.json"
    for path, name in ((global_path, "cloud"), (local_path, "folder")):
        path.write_text(json.dumps({"kollabor": {"llm": {"profiles": {
            name: {"provider": "anthropic", "model": "example"}
        }}}}), encoding="utf-8")
    monkeypatch.setattr(profile_module, "get_existing_global_config_path", lambda: global_path)
    monkeypatch.setattr(profile_module, "get_local_config_path_candidates", lambda folder=None: [local_path])
    monkeypatch.setattr(ProfileManager, "_detect_oauth_provider", lambda self: None)
    manager = ProfileManager()
    replace = profile_module.os.replace

    def deny_folder(source, destination):
        if Path(destination) == local_path:
            raise PermissionError("denied")
        return replace(source, destination)

    monkeypatch.setattr(profile_module.os, "replace", deny_folder)
    assert manager.remove_provider_profiles("anthropic") == ["cloud"]
    assert manager.provider_removal_failed_scopes == ["for this folder"]
    assert "folder" in json.loads(local_path.read_text())["kollabor"]["llm"]["profiles"]
    assert not json.loads(global_path.read_text())["kollabor"]["llm"]["profiles"]
