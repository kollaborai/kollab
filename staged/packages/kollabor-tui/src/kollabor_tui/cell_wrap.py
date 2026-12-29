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
    sgr_history = []
    parts = _ANSI.split(text)
    escapes = iter(_ANSI.findall(text))
    for index, part in enumerate(parts):
        if index:
            escape = next(escapes)
            rows[-1] += escape
            if escape.startswith("\x1b[") and escape.endswith("m"):
                sgr_history.append(escape)
        for grapheme in iter_graphemes(part):
            if grapheme == "\t":
                # Expand tabs consistently before rendering and measuring.
                spaces = 8 - column % 8
                for _ in range(spaces):
                    if column >= width:
                        if sgr_history:
                            rows[-1] += "\x1b[0m"
                        rows.append("".join(sgr_history))
                        column = 0
                    rows[-1] += " "
                    column += 1
                continue
            cells = max(0, wcswidth(grapheme))
            if cells and column and column + cells > width:
                if sgr_history:
                    rows[-1] += "\x1b[0m"
                rows.append("".join(sgr_history))
                column = 0
            if cells > width:
                # A double-cell grapheme cannot fit in a one-cell region.
                grapheme, cells = "�", 1
            rows[-1] += grapheme
            column += cells

    return rows


def cell_width(text: str) -> int:
    """Return display width, excluding terminal escape sequences."""
    return max(0, wcswidth(_ANSI.sub("", text)))
