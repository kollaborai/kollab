from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from kollabor_ai.loadout_manager import Loadout
from kollabor_ai.providers.registry import ProviderRegistry
from plugins.resume_conversation_plugin import ResumeConversationPlugin


@pytest.mark.asyncio
async def test_empty_provider_text_keeps_the_deterministic_session_title():
    plugin = ResumeConversationPlugin()
    plugin.config = {"kollabor.llm.jobs": {"utility": {"use": "Utility"}}}
    plugin.llm_service = SimpleNamespace(
        profile_manager=SimpleNamespace(
            get_profile=lambda name: SimpleNamespace(
                to_dict=lambda: {"provider": "openai", "model": name}
            )
        )
    )
    provider = SimpleNamespace(
        call=AsyncMock(return_value=SimpleNamespace(get_text_content=lambda: None))
    )

    with patch(
        "kollabor_ai.loadout_manager.LoadoutManager.get",
        new=lambda _manager, name: Loadout(
            name=name, provider_profile=name, model=name
        ),
    ), patch(
        "kollabor_ai.providers.registry.create_config_from_profile",
        return_value=SimpleNamespace(model="Utility"),
    ), patch.object(
        ProviderRegistry, "get_provider", new=AsyncMock(return_value=provider)
    ):
        titles = await plugin._generate_session_titles(
            [{"topics": ["known topic"], "working_directory": "/tmp/project"}]
        )

    assert titles == ["Known Topic - project"]
