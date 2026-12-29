"""Nested task markup in an ACP reply must not reach the user raw (#2322)."""

from kollabor.llm.acp_orchestrator import _explain_unexecuted_hub_task_tags


def test_nested_task_markup_is_not_shown_raw():
    raw = (
        '<task_checkpoint id="outer">example: '
        '<task_complete id="inner">done</task_complete>'
        '</task_checkpoint>'
    )

    shown = _explain_unexecuted_hub_task_tags(raw)

    assert "<task_" not in shown
    assert "example:" in shown
    assert "done" in shown
