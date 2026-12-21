"""A custom provider's default remains available when its catalog is cold (#2343)."""

from types import SimpleNamespace

from kollabor_ai.loadout_manager import LoadoutManager
from kollabor_ai.profile_manager import LLMProfile


def test_custom_provider_default_is_a_loadout_without_catalog(monkeypatch):
    profile = LLMProfile(
        name="local",
        provider="custom",
        model="qwen3-32b",
        base_url="http://localhost:1234/v1",
        hidden_models=(),
    )
    manager = LoadoutManager(
        SimpleNamespace(
            config=None,
            list_profiles=lambda: [profile],
            get_profile=lambda name: profile,
        ),
        config=SimpleNamespace(
            get=lambda key, default=None: (
                {} if key == "kollabor.llm.loadouts" else default
            )
        ),
    )
    monkeypatch.setattr(manager, "_cached_catalog", lambda _profile, max_age=0: [])

    assert "qwen3-32b" in {loadout.name for loadout in manager.list_loadouts()}
