from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from kollabor_ai.loadout_manager import Loadout
from kollabor_ai.providers.registry import ProviderRegistry
from plugins.context_compaction_plugin import ContextCompactionPlugin
from plugins.resume_conversation_plugin import ResumeConversationPlugin


class _Config:
    def get(self, key, default=None):
        return {
            "kollabor.llm.jobs": {
                "utility": {"use": "Utility"},
                "default": {"use": "Default"},
            }
        }.get(key, default)


def _profiles():
    return SimpleNamespace(
        get_profile=lambda name: SimpleNamespace(
            to_dict=lambda: {"provider": "openai", "model": name}
        ),
        get_active_profile=lambda: None,
    )


def _loadout(_manager, name):
    return Loadout(name=name, provider_profile=name, model=name)


@pytest.mark.asyncio
async def test_compaction_uses_default_after_utility_call_fails():
    plugin = ContextCompactionPlugin.__new__(ContextCompactionPlugin)
    plugin.config = _Config()
    plugin._profile_manager = _profiles()
    plugin._llm_service = SimpleNamespace(api_service=SimpleNamespace(_provider=None))
    plugin._compaction_round = 0
    plugin._last_summarization_model = None
    plugin._last_compaction_duration_seconds = None
    plugin._call_provider_with_retry = AsyncMock(
        side_effect=[RuntimeError("Utility failed"), "Default summary"]
    )
    configured = []

    with patch("kollabor_ai.loadout_manager.LoadoutManager.get", new=_loadout), patch(
        "kollabor_ai.providers.registry.create_config_from_profile",
        side_effect=lambda data: configured.append(data["model"]) or object(),
    ), patch.object(
        ProviderRegistry, "get_provider", new=AsyncMock(return_value=object())
    ):
        result = await plugin._call_summarization_llm("history", "system", 100)

    assert result == "Default summary"
    assert configured == ["Utility", "Default"]


@pytest.mark.asyncio
async def test_session_title_uses_default_after_utility_response_is_invalid():
    plugin = ResumeConversationPlugin()
    plugin.config = _Config()
    plugin.llm_service = SimpleNamespace(profile_manager=_profiles())
    provider = SimpleNamespace(call=AsyncMock(side_effect=["[]", '["Default title"]']))
    configured = []

    with patch("kollabor_ai.loadout_manager.LoadoutManager.get", new=_loadout), patch(
        "kollabor_ai.providers.registry.create_config_from_profile",
        side_effect=lambda data: configured.append(data["model"]) or object(),
    ), patch.object(
        ProviderRegistry, "get_provider", new=AsyncMock(return_value=provider)
    ):
        title = await plugin._generate_session_title(
            {"topics": ["known topic"], "working_directory": "/tmp/project"}
        )

    assert title == "Default title"
    assert configured == ["Utility", "Default"]
