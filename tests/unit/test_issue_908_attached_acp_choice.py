"""Attached /llm ACP choices must reach the daemon without shared profile writes."""

import pytest

from tests.unit.test_issue_594_attach_resolve_before_close import _FakeProfileManager, _profile, _state


class _Harness:
    active = True
    _loadout_override = None

    def __init__(self):
        self.options = [
            {"id": "model", "category": "model", "type": "select", "currentValue": "old",
             "options": [{"value": "old"}, {"value": "new"}]},
            {"id": "effort", "category": "thought_level", "type": "select", "currentValue": "low",
             "options": [{"value": "low"}, {"value": "high"}]},
        ]

    def advertised_config_options(self):
        return self.options

    async def set_config_option(self, option_id, value, persist=False):
        option = next(row for row in self.options if row["id"] == option_id)
        option["currentValue"] = value
        return self.options


@pytest.mark.asyncio
async def test_attached_acp_model_and_effort_are_applied_without_profile_mutation():
    profile = _profile("harness", "acp")
    profiles = _FakeProfileManager([profile], "harness")
    harness = _Harness()
    state = _state(profiles, harness)
    before = (profile.model, getattr(profile, "effort", ""))

    snapshot = await state.set_active_profile("harness", persist=False, model="new", effort="high")

    assert (harness.options[0]["currentValue"], harness.options[1]["currentValue"]) == ("new", "high")
    assert (profile.model, getattr(profile, "effort", "")) == before
    assert snapshot.name == "harness"
    assert profiles.update_calls == []
