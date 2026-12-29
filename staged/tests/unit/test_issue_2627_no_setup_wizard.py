"""The old provider setup wizard, which nothing opened any more, is gone (#2627)."""

import importlib.util
import unittest
from pathlib import Path

ALTVIEWS = Path(__file__).resolve().parents[2] / "plugins" / "altview"


class TestNoOrphanedSetupWizard(unittest.TestCase):
    def test_old_wizard_module_is_gone(self):
        self.assertIsNone(importlib.util.find_spec("plugins.altview.setup_altview"))

    def test_no_altview_claims_the_core_setup_command(self):
        # Core /setup owns the name, so an altview declaring it is never registered.
        claims = [p.name for p in ALTVIEWS.glob("*.py") if 'plugin_type="setup"' in p.read_text()]
        self.assertEqual(claims, [])


if __name__ == "__main__":
    unittest.main()
