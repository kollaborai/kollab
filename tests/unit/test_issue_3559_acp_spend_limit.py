"""ACP cost reports count once per process in the chat's spend limit."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from kollabor.llm.acp_orchestrator import ACPOrchestrator
from kollabor_agent.spend_limit import SpendLimit


@pytest.fixture
def harness(tmp_path):
    stats = {"total_cost_usd": 0.0}
    llm = SimpleNamespace(session_stats=stats, message_display_service=None)
    bus = Mock()
    bus.get_service.side_effect = lambda name: llm if name == "llm_service" else None
    acp = ACPOrchestrator(bus)
    llm.spend_limit = SpendLimit(tmp_path, lambda: "Lapis", stats, lambda: acp.reports_cost is not False)
    return acp, llm


def test_reports_count_only_new_usd_and_restart(harness):
    acp, llm = harness
    for cost in ({"amount": "0.12", "currency": "usd"}, None,
                 {"amount": 0.2, "currency": "USD"}, {"amount": 0.05, "currency": "USD"}):
        acp._count_spend_report(cost)
    assert llm.session_stats["total_cost_usd"] == pytest.approx(0.25)
    assert acp.reports_cost is True


@pytest.mark.parametrize("amount", [True, -1, "nan", "inf", {}, None])
def test_invalid_dollar_amount_is_not_a_report(harness, amount):
    acp, llm = harness
    acp._count_spend_report({"amount": amount, "currency": "USD"})
    assert llm.session_stats["total_cost_usd"] == 0
    assert acp.reports_cost is None


def test_other_currency_is_unknown(harness):
    acp, llm = harness
    acp._count_spend_report({"amount": 2, "currency": "EUR"})
    assert llm.session_stats["total_cost_usd"] == 0
    assert acp.reports_cost is False
