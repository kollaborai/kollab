"""Custom providers own their supported effort values; the shared catalog cannot refuse them (#2312)."""

# ruff: noqa: F811

import pytest
from test_issue_2312_agent_model_persistence import PROFILES, engine, start, write_config  # noqa: F401

from kollabor_ai import model_registry


@pytest.mark.asyncio
async def test_custom_provider_effort_outside_global_catalog_rides_on_start(engine, monkeypatch):
    write_config(engine.home, {**PROFILES, "custom": {**PROFILES["alpha"], "model": "shared-model"}})
    monkeypatch.setattr(model_registry, "effort_levels", lambda model: ["low"] if model == "shared-model" else None)

    response = await start(engine, profile="custom", model="shared-model", effort="xhigh")

    assert response.status_code == 200, response.json()
    assert engine.spawned[-1] == {"profile": "custom", "model": "shared-model", "effort": "xhigh"}
    assert (response.json()["model"], response.json()["effort"]) == ("shared-model", "xhigh")
