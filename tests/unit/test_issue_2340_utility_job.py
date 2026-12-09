from __future__ import annotations

from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from kollabor_ai.loadout_manager import Loadout
from plugins.context_compaction_plugin import ContextCompactionPlugin


class _Config:
    def __init__(self, values):
        self.values = values

    def get(self, key, default=None):
        return self.values.get(key, default)


class _Profile:
    def __init__(self, name):
        self.name = name

    def to_dict(self):
        return {"provider": "openai", "model": self.name, "api_key": "test"}


class TestUtilityJobForCompaction(IsolatedAsyncioTestCase):
    def _plugin(self, utility="", utility_fallback=""):
        config = _Config(
            {
                "kollabor.llm.jobs": {
                    "default": {"use": "Default Profile"},
                    "utility": {"use": utility, "fallback": utility_fallback},
                },
            }
        )
        profiles = {
            name: _Profile(name)
            for name in ("Default Profile", "Utility Profile", "Utility Fallback")
        }
        manager = SimpleNamespace(get_profile=profiles.get, get_active_profile=lambda: None)
        plugin = ContextCompactionPlugin.__new__(ContextCompactionPlugin)
        plugin.config = config
        plugin._profile_manager = manager
        plugin._llm_service = SimpleNamespace(api_service=SimpleNamespace(_provider=None))
        plugin._compaction_round = 0
        plugin._last_summarization_model = None
        plugin._last_compaction_duration_seconds = None
        return plugin

    async def _call(self, plugin, provider_call):
        from kollabor_ai.providers.registry import ProviderRegistry

        created = []

        def make_config(profile_data):
            created.append(dict(profile_data))
            return SimpleNamespace(provider="openai", model=profile_data["model"])

        def get_loadout(_manager, name):
            return Loadout(name=name, provider_profile=name, model=name)

        with patch("kollabor_ai.loadout_manager.LoadoutManager.get", get_loadout), patch(
            "kollabor_ai.providers.registry.create_config_from_profile",
            side_effect=make_config,
        ), patch.object(ProviderRegistry, "get_provider", new=provider_call):
            result = await plugin._call_summarization_llm(
                "history", "system", 2000
            )
        return result, created

    async def test_compaction_uses_utility_profile_when_set(self):
        plugin = self._plugin(utility="Utility Profile")
        provider = SimpleNamespace(call=AsyncMock(return_value="summary text"))
        plugin._call_provider_with_retry = AsyncMock(return_value="summary text")

        result, profiles = await self._call(plugin, AsyncMock(return_value=provider))

        self.assertEqual(result, "summary text")
        self.assertEqual([profile["model"] for profile in profiles], ["Utility Profile"])

    async def test_compaction_uses_default_profile_when_utility_is_unset(self):
        plugin = self._plugin()
        provider = SimpleNamespace(call=AsyncMock(return_value="summary text"))
        plugin._call_provider_with_retry = AsyncMock(return_value="summary text")

        result, profiles = await self._call(plugin, AsyncMock(return_value=provider))

        self.assertEqual(result, "summary text")
        self.assertEqual([profile["model"] for profile in profiles], ["Default Profile"])

    async def test_utility_call_failure_uses_utility_fallback_profile(self):
        plugin = self._plugin(
            utility="Utility Profile", utility_fallback="Utility Fallback"
        )
        provider = object()
        get_provider = AsyncMock(return_value=provider)
        plugin._call_provider_with_retry = AsyncMock(
            side_effect=[RuntimeError("utility failed"), "summary text"]
        )

        result, profiles = await self._call(plugin, get_provider)

        self.assertEqual(result, "summary text")
        self.assertEqual(
            [profile["model"] for profile in profiles],
            ["Utility Profile", "Utility Fallback"],
        )


    async def test_explicit_compaction_profile_still_wins(self):
        plugin = self._plugin(utility="Utility Profile")
        plugin._profile_manager.get_profile = {
            name: _Profile(name)
            for name in ("Default Profile", "Utility Profile", "Compaction Profile")
        }.get
        plugin.config.values["plugins.context_compaction.summarization_profile"] = (
            "Compaction Profile"
        )
        plugin._call_provider_with_retry = AsyncMock(return_value="summary text")

        result, profiles = await self._call(plugin, AsyncMock(return_value=object()))

        self.assertEqual(result, "summary text")
        self.assertEqual(
            [profile["model"] for profile in profiles], ["Compaction Profile"]
        )

    async def test_fast_model_does_not_replace_the_utility_model(self):
        plugin = self._plugin(utility="Utility Profile")
        plugin.config.values["kollabor.llm.fast_model"] = "fast-model"
        plugin._call_provider_with_retry = AsyncMock(return_value="summary text")

        result, profiles = await self._call(plugin, AsyncMock(return_value=object()))

        self.assertEqual(result, "summary text")
        self.assertEqual([profile["model"] for profile in profiles], ["Utility Profile"])

    async def test_fast_model_still_applies_when_utility_is_unset(self):
        plugin = self._plugin()
        plugin.config.values["kollabor.llm.fast_model"] = "fast-model"
        plugin._call_provider_with_retry = AsyncMock(return_value="summary text")

        result, profiles = await self._call(plugin, AsyncMock(return_value=object()))

        self.assertEqual(result, "summary text")
        self.assertEqual([profile["model"] for profile in profiles], ["fast-model"])
