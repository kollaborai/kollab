"""Knock Back on a missed knock from the web Knocks panel (#3037)."""

import pytest

from kollabor.panels import PanelError
from tests.unit.test_panels_connect import KNOCKS, Hub

MISSED = "missed:" + "2" * 32


@pytest.mark.asyncio
async def test_a_missed_knock_offers_knock_back():
    panel = await KNOCKS.describe(Hub(), {})
    missed = next(row for row in panel["rows"] if row["id"] == MISSED)
    assert missed["actions"][0] == "knock_back"
    assert {"id": "knock_back", "label": "Knock Back"} in panel["row_actions"]


@pytest.mark.asyncio
async def test_knock_back_calls_the_device_back_with_a_stock_line():
    hub = Hub(line="knocking on kollabor.ai/c/0011223344556677, rings for 5:00")
    result = await KNOCKS.act(hub, "knock_back", {"id": MISSED})
    assert ("knocks", "knock_back", {"id": "2" * 32, "text": "Returning your knock."}) in hub.calls
    assert result["ok"] and result["message"] == "Knocking on kollabor.ai/c/0011223344556677, rings for 5:00."


@pytest.mark.asyncio
async def test_only_a_missed_knock_can_be_knocked_back():
    with pytest.raises(PanelError) as err:
        await KNOCKS.act(Hub(), "knock_back", {"id": "ringing:" + "1" * 32})
    assert err.value.status == 404


@pytest.mark.asyncio
async def test_the_overview_says_ringing_or_missed_not_waiting():
    # KnockService.waiting() counts ringing plus missed; "waiting" read as ringing.
    from tests.unit.test_panels_connect import CONNECT, SNAP

    panel = await CONNECT.describe(Hub(dict(SNAP, knocks=2)), {})
    assert {"label": "Knocks", "value": "2 ringing or missed"} in panel["summary"]
