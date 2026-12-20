"""Terminal-cell-aware wrapping for rendered TUI rows."""

import re

from wcwidth import iter_graphemes, wcswidth

# Keep escape sequences intact; they do not occupy display cells.
_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")


def wrap_cells(text: str, width: int) -> list[str]:
    """Split at terminal cell boundaries without discarding text or ANSI codes."""
    width = max(1, width)
    rows = [""]
    column = 0
    parts = _ANSI.split(text)
    escapes = iter(_ANSI.findall(text))
    for index, part in enumerate(parts):
        if index:
            rows[-1] += next(escapes)
        for grapheme in iter_graphemes(part):
            cells = max(0, wcswidth(grapheme))
            if cells and column and column + cells > width:
                rows.append("")
                column = 0
            rows[-1] += grapheme
            column += cells

    return rows


def cell_width(text: str) -> int:
    """Return display width, excluding terminal escape sequences."""
    return max(0, wcswidth(_ANSI.sub("", text)))
