"""Terminal Add Provider environment key toggle (#2393)."""

import asyncio
from types import SimpleNamespace

from plugins.altview.add_provider_altview import AddProviderAltView


def test_api_key_provider_includes_env_toggle_and_space_toggles_it():
    view = AddProviderAltView()
    view._provider = SimpleNamespace(
        provider="anthropic", needs_key=True, base_url_required=False,
        key="anthropic", default_base_url="", default_model="claude",
        oauth=False,
    )
    view._name = "Work Claude"
    view._configure_fields()
    assert view._fields[0][0] == "api_key_env"
    view._field_index = 0
    asyncio.run(view._connect_input("Space", " "))
    assert view._api_key_env_enabled
    assert view._env_key_name() == "KOLLAB_WORK_CLAUDE_API_KEY"
    asyncio.run(view._connect_input("Space", " "))
    assert not view._api_key_env_enabled
