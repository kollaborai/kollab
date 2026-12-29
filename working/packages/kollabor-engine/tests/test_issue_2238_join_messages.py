"""Use This Computer's Network messages end with one period (#2238)."""

from unittest.mock import AsyncMock

import pytest
from test_issue_1844_computer_network import ACTION, _home, _new, client, folder, no_waiting  # noqa: F401


@pytest.mark.asyncio
async def test_a_refusal_that_ends_with_a_period_is_not_doubled(client, folder):  # noqa: F811
    reason = "Only your main device can add new devices. Make the code on laptop."
    _home(folder, hub_enrollment_offer=AsyncMock(return_value={"error": "x", "reason": reason}))
    _new(folder)

    body = (await client.post(ACTION, json={})).json()

    assert body["message"] == f"Could not create a join code in me: {reason}"


@pytest.mark.asyncio
async def test_a_refused_accept_that_ends_with_a_period_is_not_doubled(client, folder):  # noqa: F811
    _home(folder, hub_connect_decide=AsyncMock(return_value="the request expired."))
    _new(folder)

    body = (await client.post(ACTION, json={})).json()

    assert body["message"] == "Could not accept this folder in me: the request expired."
