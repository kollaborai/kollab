"""A provider's models can be switched off; only the ones left on show in pickers (#2343)."""

import json
from types import SimpleNamespace

import pytest

from kollabor_ai.loadout_manager import LoadoutManager
from kollabor_ai.profile_manager import LLMProfile


class _Config:
    def get(self, key, default=None):
        return {} if key == "kollabor.llm.loadouts" else default


def test_hidden_models_round_trip_through_the_profile_dict():
    profile = LLMProfile.from_dict(
        "local",
        {"provider": "custom", "model": "qwen3-32b", "hidden_models": ["llama-4-scout", "nomic-embed-text"]},
    )
    assert profile.hidden_models == ("llama-4-scout", "nomic-embed-text")
    assert profile.to_dict()["hidden_models"] == ["llama-4-scout", "nomic-embed-text"]
    assert "hidden_models" not in LLMProfile.from_dict("plain", {"provider": "custom"}).to_dict()


def test_pickers_drop_hidden_models_but_keep_the_profile_default(monkeypatch):
    profile = LLMProfile(
        name="local", provider="custom", model="qwen3-32b", base_url="http://localhost:1234/v1",
        hidden_models=("qwen3-32b", "llama-4-scout"),
    )
    pm = SimpleNamespace(
        config=None, list_profiles=lambda: [profile], get_profile=lambda n: profile if n == "local" else None
    )
    manager = LoadoutManager(pm, config=_Config())
    catalog = [{"id": "qwen3-32b"}, {"id": "llama-4-scout"}, {"id": "qwen3-coder-30b"}]
    monkeypatch.setattr(manager, "_cached_catalog", lambda p, max_age=0: catalog)

    assert set(manager.models_for_profile(profile)) == {"qwen3-32b", "qwen3-coder-30b"}
    assert {row["model"] for row in manager.list_choices()} == {"qwen3-32b", "qwen3-coder-30b"}
    assert {loadout.name for loadout in manager.list_loadouts()} == {"qwen3-32b", "qwen3-coder-30b"}


def test_hidden_models_save_to_config_and_clear(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    (tmp_path / "work").mkdir()
    monkeypatch.chdir(tmp_path / "work")
    from kollabor_ai.profile_manager import ProfileManager
    from kollabor_config.service import ConfigService

    path = tmp_path / ".kollab" / "config.json"

    def reload():
        return ProfileManager(ConfigService(path, None, fast_mode=True)).get_profile("local")

    pm = ProfileManager(ConfigService(path, None, fast_mode=True))
    pm.create_profile(
        name="local", base_url="http://localhost:1234/v1", model="qwen3-32b",
        api_key="test-key", provider="custom", save_to_config=True,
    )
    assert pm.update_profile("local", hidden_models=["llama-4-scout"], save_to_config=True)
    assert "llama-4-scout" in path.read_text(encoding="utf-8")
    assert reload().hidden_models == ("llama-4-scout",)

    assert pm.update_profile("local", hidden_models=[], save_to_config=True)
    assert reload().hidden_models == ()
    assert "hidden_models" not in json.dumps(json.loads(path.read_text(encoding="utf-8")))


def test_enrolled_profiles_keep_hidden_models_as_a_checked_override(monkeypatch):
    from kollabor_ai.profile_manager import ProfileManager
    from kollabor_config import provisioned_state as ps

    assert "hidden_models" in ps._PROFILE_OVERRIDE_FIELDS
    ps._validate_profile_overrides({"hidden_models": ["llama-4-scout"]})
    for bad in ("llama-4-scout", [1], ["x" * 129], ["m"] * 1001):
        with pytest.raises(ps.ProvisionedStateError):
            ps._validate_profile_overrides({"hidden_models": bad})

    saved = {}

    class _State:
        def update_profile_preferences(self, name, preferences, **_):
            saved[name] = preferences
            return True

    monkeypatch.setattr(ps, "ProvisionedStateFile", _State)
    profile = LLMProfile(name="team", provider="custom", model="m1", hidden_models=("m2",))
    assert ProfileManager._persist_provisioned_profile(profile)
    assert saved["team"]["hidden_models"] == ["m2"]
