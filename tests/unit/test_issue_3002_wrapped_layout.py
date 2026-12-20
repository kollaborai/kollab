"""Regression coverage for painted terminal rows in layout and redraw."""

from unittest.mock import MagicMock

import pytest

from kollabor_tui.render_layout import LayoutArea, LayoutManager
from kollabor_tui.terminal_renderer import TerminalRenderer


@pytest.mark.parametrize(
    ("line", "width", "expected"),
    [
        ("abcdef", 4, 2),
        ("\x1b[31mabcdef\x1b[0m", 4, 2),
        ("界界", 3, 2),
        ("e\u0301e\u0301", 2, 1),
        ("👩‍💻x", 2, 2),
    ],
)
def test_content_height_uses_terminal_cells(line, width, expected):
    assert LayoutArea("test", content=[line]).get_content_height(width) == expected


def test_stacked_regions_and_render_keep_wrapped_content():
    layout = LayoutManager(4, 24)
    layout.update_area_content("thinking", ["abcdef"])
    layout.update_area_content("input", ["next"])
    regions = layout.calculate_layout()
    assert regions["thinking"].height == 2
    assert regions["input"].y == 3
    assert layout.render_areas(regions)[:2] == ["abcd", "ef"]


@pytest.mark.asyncio
async def test_redraw_clears_wrapped_rows_when_content_shrinks():
    renderer = TerminalRenderer()
    output = []
    renderer.terminal_state = MagicMock()
    renderer.terminal_state.get_size.return_value = (4, 24)
    renderer.terminal_state.write_raw = output.append
    await renderer._render_lines(["界界界", "end"])
    output.clear()
    await renderer._render_lines(["x", "end"])
    result = "".join(output)
    assert "\x1b[2A" in result
    assert result.count("\x1b[2K") >= 3
    assert "end" in result


def test_wide_status_columns_wrap_without_clipping_ansi():
    layout = LayoutManager(80, 24)
    layout.update_area_content("status_a", ["\x1b[31m" + "界" * 14 + "\x1b[0m"])
    layout.update_area_content("status_b", ["second"])
    regions = layout.calculate_layout()
    assert regions["status_a"].height == 2
    rows = layout.render_areas(regions)
    assert "界" * 12 in rows[0]
    assert "second" in rows[0]
    assert "界" * 2 in rows[1]


@pytest.mark.asyncio
async def test_invalidated_cache_clears_old_wrapped_rows():
    renderer = TerminalRenderer()
    output = []
    renderer.terminal_state = MagicMock()
    renderer.terminal_state.get_size.return_value = (4, 24)
    renderer.terminal_state.write_raw = output.append
    await renderer._render_lines(["abcdef", "end"])
    renderer.invalidate_render_cache()
    output.clear()
    await renderer._render_lines(["123456789", "end"])
    assert "\x1b[2A" in "".join(output)
    assert "".join(output).count("\x1b[2K") >= 3
