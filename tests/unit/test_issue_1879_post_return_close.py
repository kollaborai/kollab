"""Regression coverage for reachable close calls in the event-loop guard."""

from __future__ import annotations

import ast
import runpy
from pathlib import Path

_unclosed = runpy.run_path(
    str(Path(__file__).with_name("test_issue_1879_unclosed_event_loops.py"))
)["_unclosed"]


def test_close_after_unconditional_return_does_not_hide_loop_leak():
    source = (
        "import asyncio\n"
        "def run():\n"
        "    loop = asyncio.new_event_loop()\n"
        "    return\n"
        "    loop.close()\n"
    )
    assert _unclosed(ast.parse(source)) == [3]
