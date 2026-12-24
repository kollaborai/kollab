"""An Always Allow contact can open local agents (#3071)."""

from __future__ import annotations

import pytest

pytest_plugins = ["tests.unit.test_issue_3071_contact_trust"]


@pytest.mark.asyncio
async def test_always_allow_contact_can_open_an_agent(owner):
    from tests.unit.test_issue_3071_contact_trust import AGENT, AGENT_ID, SENDER, contact

    contact(owner, SENDER, "open")

    await owner.attach_target(SENDER, AGENT_ID, AGENT)
