from types import SimpleNamespace

import pytest
from kollabor_engine import device_settings_resources
from kollabor_engine.routes import prompts


@pytest.mark.asyncio
async def test_remote_prompt_section_can_round_trip_existing_include(tmp_path, monkeypatch):
    stored = 'Intro\n<trender type="include" file="existing.md" />\nOutro'
    saved = []

    class Walker:
        def walk(self, _bundle):
            return [SimpleNamespace(key="intro", kind="editable")]

    class Store:
        def save_override(self, bundle, key, content):
            saved.append((bundle, key, content))
            return tmp_path / "override.md"

    monkeypatch.setattr(prompts, "get_walker", lambda: Walker())
    monkeypatch.setattr(prompts, "get_store", lambda: Store())
    monkeypatch.setattr(prompts, "_resolve_bundle", lambda *_: None)
    monkeypatch.setattr(prompts, "read_section", lambda *_: {"content": stored})
    monkeypatch.setattr(device_settings_resources, "_remote_prompt_walker", lambda _workspace: Walker())

    result = await device_settings_resources.call_device_resource(
        {
            "method": "PUT",
            "resource": "/prompts/default/sections/intro",
            "body": {"content": stored},
        },
        workspace=str(tmp_path),
        writable=True,
    )

    assert result["overridden"] is True
    assert saved == [("default", "intro", stored)]
