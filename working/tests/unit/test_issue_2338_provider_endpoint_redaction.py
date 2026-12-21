"""Provider detail surfaces must show display-safe endpoint URLs."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from kollabor.panels import providers as providers_panel
from kollabor_ai.profile_manager import LLMProfile
from plugins.altview.providers_altview import ProvidersAltView


@pytest.mark.asyncio
async def test_provider_details_redact_endpoint_credentials(monkeypatch):
    profile = LLMProfile(
        name="connection",
        provider="custom",
        base_url="https://alice:secret@example.test/v1?token=secret",
    )
    profile_manager = SimpleNamespace(config=None)
    monkeypatch.setattr(providers_panel, "provider_profiles", lambda _: [profile])
    monkeypatch.setattr(
        providers_panel,
        "get_jobs",
        lambda _: {
            job: SimpleNamespace(use="", fallback="")
            for job in providers_panel.JOBS
        },
    )
    monkeypatch.setattr(
        providers_panel,
        "LoadoutManager",
        lambda *args, **kwargs: SimpleNamespace(
            models_for_profile=lambda _: [], get=lambda _: None
        ),
    )
    response = await providers_panel.ProvidersPanel().describe(
        SimpleNamespace(_profile_manager=profile_manager), {}
    )
    rendered: list[str] = []

    class Renderer:
        def get_terminal_size(self):
            return 120, 35

        def clear_screen(self):
            rendered.clear()

        def write_at(self, x, y, text, attr=""):
            rendered.append(text)

    view = ProvidersAltView()
    view.set_context(profile_manager=profile_manager)
    monkeypatch.setattr(
        "kollabor_ai.loadout_manager.LoadoutManager",
        lambda *args, **kwargs: SimpleNamespace(models_for_profile=lambda _: []),
    )
    await view.on_enter(Renderer())
    await view.render_frame(0.1)

    assert response["rows"][0]["detail"]["base_url"] == "https://example.test/v1"
    assert "alice" not in " ".join(rendered)
    assert "secret" not in " ".join(rendered)
