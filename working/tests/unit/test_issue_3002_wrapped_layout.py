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


def test_wrapped_sgr_isolated_from_neighbor_and_continues():
    import re

    layout = LayoutManager(80, 24)
    layout.update_area_content("status_a", ["\x1b[31m" + "界" * 14 + "\x1b[0m"])
    layout.update_area_content("status_b", ["second"])
    rows = layout.render_areas(layout.calculate_layout())

    # Track the foreground independently through the emitted SGR stream.
    color = "default"
    observed = []
    for row in rows:
        for token in re.findall(r"\x1b\[[0-9;]*m|.", row):
            if token in ("\x1b[m", "\x1b[0m", "\x1b[39m"):
                color = "default"
            elif token == "\x1b[31m":
                color = "red"
            elif token in ("界", "s"):
                observed.append((token, color))
    assert observed == [("界", "red")] * 12 + [("s", "default")] + [("界", "red")] * 2


def test_cell_wrap_tabs_and_narrow_wide_character():
    from kollabor_tui.cell_wrap import wrap_cells

    assert wrap_cells("a\tb", 4) == ["a   ", "    ", "b"]
    assert wrap_cells("a\tb", 8) == ["a       ", "b"]
    assert wrap_cells("界x", 1) == ["�", "x"]
    assert wrap_cells("ab  x", 4) == ["ab  ", "x"]
    assert wrap_cells("abcd\tx", 4) == ["abcd", "    ", "x"]


def test_status_composition_keeps_trailing_spaces_and_unclosed_style_local():
    layout = LayoutManager(80, 24)
    layout.update_area_content("status_a", ["\x1b[31mred  "])
    layout.update_area_content("status_b", ["second"])
    row = layout.render_areas(layout.calculate_layout())[0]
    assert "red  \x1b[0m" in row
    assert row.index("\x1b[0m") < row.index("second")


@pytest.mark.asyncio
async def test_renderer_uses_same_tab_expansion_as_row_count():
    renderer = TerminalRenderer()
    output = []
    renderer.terminal_state = MagicMock()
    renderer.terminal_state.get_size.return_value = (4, 24)
    renderer.terminal_state.write_raw = output.append
    await renderer._render_lines(["abcd\tx", "end"])
    assert renderer.last_line_count == 4
    assert "abcd    x" in "".join(output)
    assert "\t" not in "".join(output)
