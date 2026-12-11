"""The setup wizard never shows API key characters on screen (#2623)."""

import unittest

from plugins.altview.setup_altview import STAGE_API_KEY, STAGE_REVIEW
from tests.unit.plugins.test_setup_altview import _fresh_view, _key, _run

# First 3 and last 4 characters appear nowhere else on screen (the hint says "format: sk-...").
KEY = "zq7ABCDEFGHIJKLMNOPQRS9w8x"


def _type_key(view):
    _run(view.handle_input(_key(name="ArrowDown")))
    _run(view.handle_input(_key(name="Enter")))
    assert view._stage == STAGE_API_KEY
    for ch in KEY:
        _run(view.handle_input(_key(char=ch)))


class TestSetupKeyMask(unittest.TestCase):
    def assert_no_key_chars(self, screen):
        self.assertIn("•" * len(KEY), screen)
        for piece in (KEY[:3], KEY[-4:]):
            self.assertNotIn(piece, screen)

    def test_key_stage_shows_bullets_only(self):
        view, renderer = _fresh_view()
        _type_key(view)
        _run(view.render_frame(0.1))
        self.assert_no_key_chars(renderer.text())

    def test_review_stage_shows_bullets_only(self):
        view, renderer = _fresh_view()
        _type_key(view)
        view._stage = STAGE_REVIEW
        _run(view.render_frame(0.1))
        screen = renderer.text()
        self.assertIn("api key", screen)
        self.assert_no_key_chars(screen)


if __name__ == "__main__":
    unittest.main()
