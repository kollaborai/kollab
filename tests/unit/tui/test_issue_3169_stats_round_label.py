"""Regression coverage for width-bounded last-round cost attribution."""

import re
from types import SimpleNamespace

import pytest

from kollabor.state.local import LocalStateService
from kollabor.state.refresher import WidgetStateRefresher
from kollabor_tui.status.core_widgets import render_stats


_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def _plain_stats(width: int, *, local: dict, remote: dict | None = None) -> str:
    ctx = SimpleNamespace(
        remote_state=remote,
        llm_service=SimpleNamespace(session_stats=local),
    )
    return _ANSI.sub("", render_stats(width, ctx))


@pytest.mark.parametrize("source", ["local", "remote"])
def test_round_label_never_exceeds_width_and_appears_at_exact_fit(source: str) -> None:
    stats = {
        "messages": 1,
        "input_tokens": 200,
        "output_tokens": 100,
        "cache_read_tokens": 0,
        "cost_usd": 0.03,
        "total_cost_usd": 0.42,
        "last_cost_model": "openai/gpt-4o",
    }
    local = stats if source == "local" else {"messages": 1, "total_cost_usd": 0.42}
    remote = stats if source == "remote" else None

    # Cover practical widths and every candidate boundary. This includes the
    # mid-width region where the base full format fits but its label does not.
    for width in range(8, 101):
        out = _plain_stats(width, local=local, remote=remote)
        assert len(out) <= width, (source, width, out)

    base = "1 msg | 300 tok | $0.42"
    round_label = "last $0.03 openai/gpt-4o"
    exact_fit = len(base) + 3 + len(round_label)
    before_fit = _plain_stats(exact_fit - 1, local=local, remote=remote)
    at_fit = _plain_stats(exact_fit, local=local, remote=remote)
    assert "openai/gpt-4o" not in before_fit
    assert "last $0.03 openai/gpt-4o" in at_fit
    assert len(at_fit) == exact_fit


def test_mixed_model_round_is_attributed_and_missing_usage_has_no_label() -> None:
    mixed = {"messages": 2, "total_cost_usd": 0.8, "cost_usd": 0.2, "last_cost_model": "mixed"}
    out = _plain_stats(80, local=mixed)
    assert "last $0.20 mixed" in out

    for state in (
        {"messages": 2, "total_cost_usd": 0.8},
        {"messages": 2, "total_cost_usd": 0.8, "cost_usd": 0.0, "last_cost_model": ""},
    ):
        out = _plain_stats(80, local=state)
        assert "last " not in out


@pytest.mark.asyncio
async def test_model_identity_survives_local_snapshot_and_remote_refresher() -> None:
    llm = SimpleNamespace(
        session_stats={
            "messages": 2,
            "cost_usd": 0.2,
            "total_cost_usd": 0.8,
            "last_cost_model": "mixed",
        },
        conversation_manager=SimpleNamespace(current_session_id="session"),
    )
    local = LocalStateService(llm_service=llm, profile_manager=None)
    snapshot = await local.get_session_stats()
    assert snapshot.to_dict()["last_cost_model"] == "mixed"

    class State:
        async def get_session_stats(self):
            return snapshot

    ctx = SimpleNamespace(remote_state={})
    await WidgetStateRefresher(ctx, State()).refresh_once()
    assert ctx.remote_state["last_cost_model"] == "mixed"
    assert "last $0.20 mixed" in _ANSI.sub("", render_stats(80, ctx))
