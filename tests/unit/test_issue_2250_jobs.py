"""Jobs configuration, migration, and fallback advice for issue #2250."""

from __future__ import annotations

import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from kollabor_config import ConfigService
from kollabor_ai.profile_manager import LLMProfile, ProfileManager
from kollabor_ai import jobs
from plugins.model_fallback_plugin import ModelFallbackPlugin


class _Config:
    def __init__(self, values):
        self.values = deepcopy(values)
        self.saved = []

    def get(self, path, default=None):
        node = self.values
        for segment in path.split("."):
            if not isinstance(node, dict) or segment not in node:
                return default
            node = node[segment]
        return node

    def save_keys(self, changes, save_target=None):
        self.saved.append((dict(changes), save_target))
        for path, value in changes.items():
            node = self.values
            segments = path.split(".")
            for segment in segments[:-1]:
                node = node.setdefault(segment, {})
            node[segments[-1]] = value
        return True

    def save_key(self, path, value, save_target=None):
        return self.save_keys({path: value}, save_target=save_target)


def _manager(config):
    manager = object.__new__(ProfileManager)
    manager.config = config
    manager._profiles = {
        "provider": LLMProfile(
            name="provider", provider="openai", model="gpt-test", api_key="test-key"
        )
    }
    manager._active_profile_name = "provider"
    return manager


def _config_with_loadouts(jobs_config=None):
    llm = {
        "loadouts": {
            "default-pick": {"provider_profile": "provider", "model": "gpt-default"},
            "voice-pick": {"provider_profile": "provider", "model": "gpt-voice"},
            "fallback-pick": {"provider_profile": "provider", "model": "gpt-fallback"},
        }
    }
    if jobs_config is not None:
        llm["jobs"] = jobs_config
    return {"kollabor": {"llm": llm}}


def test_get_jobs_returns_all_jobs_and_malformed_entries_are_empty():
    config = _Config(
        {"kollabor": {"llm": {"jobs": {
            "default": {"use": "main", "fallback": "backup"},
            "voice": "not-an-object",
            "utility": {"use": 12, "fallback": None},
        }}}}
    )

    assert jobs.get_jobs(config) == {
        "default": jobs.Job(use="main", fallback="backup"),
        "voice": jobs.Job(),
        "utility": jobs.Job(),
    }


def test_set_job_writes_only_given_fields_to_the_selected_config_level():
    config = _Config(_config_with_loadouts({"default": {"use": "old", "fallback": "keep"}}))

    jobs.set_job(config, "default", use="new", level="project")

    assert config.saved == [
        ({"kollabor.llm.jobs.default.use": "new"}, "local")
    ]
    assert jobs.get_jobs(config)["default"] == jobs.Job(use="new", fallback="keep")


def test_resolve_uses_job_profiles_and_default_for_unset_voice_and_utility():
    config = _Config(_config_with_loadouts({
        "default": {"use": "default-pick", "fallback": "fallback-pick"},
        "voice": {"use": "voice-pick"},
        "utility": {},
    }))
    profile_manager = _manager(config)

    assert jobs.resolve(config, profile_manager, "default").name == "default-pick"
    assert jobs.resolve(config, profile_manager, "voice").name == "voice-pick"
    assert jobs.resolve(config, profile_manager, "utility").name == "default-pick"
    assert jobs.resolve(config, profile_manager, "voice", fallback=True) is None
    assert jobs.resolve(config, profile_manager, "default", fallback=True).name == "fallback-pick"
    assert jobs.resolve(config, profile_manager, "mystery") is None


def test_clear_profile_removes_every_job_use_and_fallback_reference():
    config = _Config(_config_with_loadouts({
        "default": {"use": "deleted", "fallback": "keep"},
        "voice": {"use": "keep", "fallback": "deleted"},
        "utility": {"use": "deleted", "fallback": "deleted"},
    }))

    assert jobs.clear_profile(config, "deleted") == [
        "default.use", "voice.fallback", "utility.use", "utility.fallback"
    ]
    assert jobs.get_jobs(config) == {
        "default": jobs.Job(use="", fallback="keep"),
        "voice": jobs.Job(use="keep", fallback=""),
        "utility": jobs.Job(),
    }


@pytest.mark.parametrize(
    ("old_key", "old_value", "job", "field"),
    [
        ("kollabor.llm.default_loadout", {"name": "default-pick", "level": "global"}, "default", "use"),
        ("plugins.model_fallback.loadout", "fallback-pick", "default", "fallback"),
        ("kollabor.voice.responder_model", "voice-pick", "voice", "use"),
    ],
)
def test_migration_copies_each_legacy_key_and_backs_up_once(
    tmp_path, monkeypatch, old_key, old_value, job, field
):
    home = tmp_path / "home"
    config_path = home / ".kollab" / "config.json"
    config_path.parent.mkdir(parents=True)
    legacy = _config_with_loadouts()
    node = legacy
    parts = old_key.split(".")
    for segment in parts[:-1]:
        node = node.setdefault(segment, {})
    node[parts[-1]] = old_value
    config_path.write_text(json.dumps(legacy), encoding="utf-8")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    config = ConfigService(config_path, fast_mode=True)
    original_backup = config_path.with_name(config_path.name + ".bak-1667")

    migrated = jobs.migrate_legacy_keys(config, config_path)

    assert jobs.get_jobs(config)[job].__getattribute__(field) == (
        str(old_value["name"]) if isinstance(old_value, dict) else old_value
    )
    assert old_key not in migrated or f"{job}.{field}" in migrated
    saved = json.loads(config_path.read_text(encoding="utf-8"))
    assert "default_loadout" not in saved.get("kollabor", {}).get("llm", {})
    assert "responder_model" not in saved.get("kollabor", {}).get("voice", {})
    assert "loadout" not in saved.get("plugins", {}).get("model_fallback", {})
    assert original_backup.exists()
    backup_contents = original_backup.read_bytes()

    assert jobs.migrate_legacy_keys(config, config_path) == []
    assert original_backup.read_bytes() == backup_contents


def test_migration_skips_missing_loadouts_and_leaves_existing_jobs_untouched(
    tmp_path, monkeypatch, caplog
):
    home = tmp_path / "home"
    config_path = home / ".kollab" / "config.json"
    config_path.parent.mkdir(parents=True)
    source = _config_with_loadouts({"default": {"use": "already-set", "fallback": ""}})
    source["kollabor"]["llm"]["default_loadout"] = {"name": "missing", "level": "global"}
    config_path.write_text(json.dumps(source), encoding="utf-8")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    config = ConfigService(config_path, fast_mode=True)

    assert jobs.migrate_legacy_keys(config, config_path) == []
    assert jobs.get_jobs(config)["default"].use == "already-set"
    assert "default_loadout" in config.get("kollabor.llm")
    assert "jobs" in caplog.text


class _Bus:
    def __init__(self, identity="agent-a"):
        self.identity = identity

    def get_service(self, name):
        if name == "hub_plugin":
            return SimpleNamespace(_identity=SimpleNamespace(identity=self.identity))
        return None


def test_fallback_plugin_uses_default_job_fallback_but_agent_override_wins():
    config = _Config(_config_with_loadouts({
        "default": {"use": "default-pick", "fallback": "fallback-pick"}
    }))
    config.values.setdefault("plugins", {}).setdefault("model_fallback", {})[
        "agents"
    ] = {}
    plugin = ModelFallbackPlugin("model_fallback", _Bus(), None, config)

    assert plugin.choice() == "fallback-pick"
    config.values["plugins"]["model_fallback"]["agents"]["agent-a"] = "agent-pick"
    assert plugin.choice() == "agent-pick"
