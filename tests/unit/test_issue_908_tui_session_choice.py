"""Saved loadouts support word filtering and small terminal rendering (#908)."""

from types import SimpleNamespace

import pytest

from kollabor_tui.key_parser import KeyPress
from plugins.altview.loadout_altview import LoadoutListAltView


def test_terminal_filter_matches_words_across_profile_model_and_effort():
    view = LoadoutListAltView()
    view._sections = [
        (
            "Profiles",
            [
                SimpleNamespace(
                    name="gpt-6-luna · max",
                    model="gpt-6-luna",
                    effort="max",
                    provider_profile="codex-cli",
                ),
                SimpleNamespace(
                    name="gpt-6-luna · low",
                    model="gpt-6-luna",
                    effort="low",
                    provider_profile="codex-cli",
                ),
            ],
        )
    ]
    view._query = "codex luna max"

    view._apply_filter()

    assert len(view._items) == 1
    assert view._items[0].effort == "max"


@pytest.mark.asyncio
@pytest.mark.parametrize("size", [(42, 12), (100, 28)])
async def test_fullscreen_picker_renders_and_navigates_at_terminal_sizes(size):
    class _Renderer:
        def __init__(self, dimensions):
            self.dimensions = dimensions
            self.rows = []

        def get_terminal_size(self):
            return self.dimensions

        def clear_screen(self):
            self.rows.clear()

        def write_at(self, _x, y, content, _style):
            self.rows.append((y, str(content)))

    view = LoadoutListAltView()
    view._renderer = _Renderer(size)
    view._view_sections = [
        (
            "Profiles",
            [
                SimpleNamespace(
                    name="gpt-6-luna · max",
                    model="gpt-6-luna",
                    effort="max",
                    provider_profile="codex-cli",
                    provider="openai_responses",
                    implicit=False,
                    temperature=None,
                    max_tokens=None,
                )
            ],
            False,
        )
    ]
    view._items = view._view_sections[0][1]
    view._unfiltered_rows = view._total_rows = 1

    assert await view.render_frame(0)
    await view.handle_input(KeyPress(name="ArrowDown", code="\x1b[B"))
    assert view._selected == 0
    assert len(view._renderer.rows) > 5
    assert all(0 <= y < size[1] for y, _row in view._renderer.rows)
