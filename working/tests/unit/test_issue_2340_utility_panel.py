import asyncio
import re

from plugins.altview.profiles_altview import ProfilesAltView


def test_profiles_panel_explains_both_utility_chores():
    class Renderer:
        def __init__(self):
            self.writes = []

        def get_terminal_size(self):
            return (120, 35)

        def clear_screen(self):
            self.writes = []

        def write_at(self, x, y, text, attr=""):
            self.writes.append(text)

    view = ProfilesAltView()
    renderer = Renderer()
    asyncio.run(view.on_enter(renderer))
    asyncio.run(view.render_frame(0.1))
    rendered = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", "\n".join(renderer.writes))

    assert "compaction summaries" in rendered.lower()
    assert "session titles" in rendered.lower()
