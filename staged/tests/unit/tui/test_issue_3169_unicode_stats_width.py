"""Regression coverage for terminal-cell width in round cost labels."""

from types import SimpleNamespace

from kollabor_tui.cell_wrap import cell_width
from kollabor_tui.status.core_widgets import render_stats


def test_round_label_with_wide_model_name_fits_terminal_columns() -> None:
    stats = {
        "messages": 1,
        "input_tokens": 200,
        "output_tokens": 100,
        "cache_read_tokens": 0,
        "cost_usd": 0.03,
        "total_cost_usd": 0.42,
        "last_cost_model": "openai/模型模型模型",
    }
    ctx = SimpleNamespace(remote_state=None, llm_service=SimpleNamespace(session_stats=stats))

    rendered = render_stats(52, ctx)

    assert cell_width(rendered) <= 52
