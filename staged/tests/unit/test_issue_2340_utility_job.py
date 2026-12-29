from __future__ import annotations

from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from kollabor_ai.loadout_manager import Loadout
from plugins.context_compaction_plugin import ContextCompactionPlugin
from plugins.resume_conversation_plugin import ResumeConversationPlugin


class _Config:
    def __init__(self, values):
        self.values = values

    def get(self, key, default=None):
        return self.values.get(key, default)


class _Profile:
    def __init__(self, name):
        self.name = name

    def to_dict(self):
        return {
            "provider": "openai",
            "model": self.name,
            "api_key": "test",
            "temperature": 0.8,
            "max_tokens": 100,
        }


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
            return Loadout(
                name=name,
                provider_profile=name,
                model=name,
                temperature=0.2,
                max_tokens=77,
            )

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

    async def test_compaction_applies_utility_loadout_generation_overrides(self):
        plugin = self._plugin(utility="Utility Profile")
        plugin._call_provider_with_retry = AsyncMock(return_value="summary text")

        result, profiles = await self._call(plugin, AsyncMock(return_value=object()))

        self.assertEqual(result, "summary text")
        self.assertEqual(profiles[0]["temperature"], 0.2)
        self.assertEqual(profiles[0]["max_tokens"], 77)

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


class TestUtilityJobForSessionTitles(IsolatedAsyncioTestCase):
    async def test_session_title_applies_utility_loadout_generation_overrides(self):
        from kollabor_ai.providers.registry import ProviderRegistry

        plugin = ResumeConversationPlugin()
        plugin.config = _Config(
            {"kollabor.llm.jobs": {"utility": {"use": "Utility Profile"}}}
        )
        plugin.llm_service = SimpleNamespace(
            profile_manager=SimpleNamespace(
                get_profile=lambda name: _Profile(name),
            )
        )
        provider = SimpleNamespace(call=AsyncMock(return_value='["A title"]'))
        configured_profiles = []
        with patch(
            "kollabor_ai.loadout_manager.LoadoutManager.get",
            new=lambda _manager, name: Loadout(
                name=name,
                provider_profile=name,
                model=name,
                temperature=0.2,
                max_tokens=77,
            ),
        ), patch(
            "kollabor_ai.providers.registry.create_config_from_profile",
            side_effect=lambda profile: configured_profiles.append(dict(profile))
            or SimpleNamespace(model=profile["model"]),
        ), patch.object(
            ProviderRegistry, "get_provider", new=AsyncMock(return_value=provider)
        ):
            title = await plugin._generate_session_title(
                {"topics": [], "working_directory": "/tmp/project"}
            )

        self.assertEqual(title, "A title")
        self.assertEqual(configured_profiles[0]["temperature"], 0.2)
        self.assertEqual(configured_profiles[0]["max_tokens"], 77)

    async def test_session_title_uses_utility_profile_when_set(self):
        from kollabor_ai.providers.registry import ProviderRegistry

        plugin = ResumeConversationPlugin()
        plugin.config = _Config(
            {
                "kollabor.llm.jobs": {
                    "default": {"use": "Default Profile"},
                    "utility": {"use": "Utility Profile"},
                }
            }
        )
        profiles = {
            name: _Profile(name) for name in ("Default Profile", "Utility Profile")
        }
        plugin.llm_service = SimpleNamespace(
            profile_manager=SimpleNamespace(
                get_profile=profiles.get, get_active_profile=lambda: None
            )
        )
        provider = SimpleNamespace(
            call=AsyncMock(return_value="Utility generated title")
        )
        configured_models = []
        with patch(
            "kollabor_ai.loadout_manager.LoadoutManager.get",
            new=lambda _manager, name: Loadout(
                name=name, provider_profile=name, model=name
            ),
        ), patch(
            "kollabor_ai.providers.registry.create_config_from_profile",
            side_effect=lambda profile: configured_models.append(profile["model"])
            or SimpleNamespace(model=profile["model"]),
        ), patch.object(
            ProviderRegistry, "get_provider", new=AsyncMock(return_value=provider)
        ):
            title = await plugin._generate_session_title(
                {
                    "topics": ["utility model title"],
                    "working_directory": "/tmp/repo",
                }
            )

        self.assertEqual(title, "Utility generated title")
        self.assertEqual(configured_models, ["Utility Profile"])
        self.assertEqual(provider.call.await_args.kwargs["messages"][0]["role"], "user")

    async def test_session_title_uses_default_profile_when_utility_is_unset(self):
        from kollabor_ai.providers.registry import ProviderRegistry

        plugin = ResumeConversationPlugin()
        plugin.config = _Config(
            {"kollabor.llm.jobs": {"default": {"use": "Default Profile"}}}
        )
        profiles = {"Default Profile": _Profile("Default Profile")}
        plugin.llm_service = SimpleNamespace(
            profile_manager=SimpleNamespace(
                get_profile=profiles.get, get_active_profile=lambda: None
            )
        )
        provider = SimpleNamespace(call=AsyncMock(return_value="Default title"))
        configured_models = []
        with patch(
            "kollabor_ai.loadout_manager.LoadoutManager.get",
            new=lambda _manager, name: Loadout(
                name=name, provider_profile=name, model=name
            ),
        ), patch(
            "kollabor_ai.providers.registry.create_config_from_profile",
            side_effect=lambda profile: configured_models.append(profile["model"])
            or SimpleNamespace(model=profile["model"]),
        ), patch.object(
            ProviderRegistry, "get_provider", new=AsyncMock(return_value=provider)
        ):
            title = await plugin._generate_session_title(
                {"topics": ["default title"], "working_directory": "/tmp/repo"}
            )

        self.assertEqual(title, "Default title")
        self.assertEqual(configured_models, ["Default Profile"])

    def test_single_session_title_parses_json_array_response(self):
        self.assertEqual(
            ResumeConversationPlugin._parse_session_titles(
                '["A useful title"]', expected=1
            ),
            ["A useful title"],
        )
