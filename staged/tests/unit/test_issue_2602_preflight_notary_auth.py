"""#2602: Developer ID preflight asks Apple to accept the notary login before the build."""

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "_apple_signing_harness", ROOT / "desktop/tests/test_apple_signing.py"
)
_harness = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_harness)
_Base = _harness.SigningContractTests


class PreflightNotaryAuthTests(unittest.TestCase):
    # Borrow the fixture-tool harness without collecting its tests again.
    setUp = _Base.setUp
    signed = _Base.signed
    run_script = _Base.run_script
    run_build = _Base.run_build
    calls = _Base.calls

    def history(self):
        return [
            args
            for tool, args in self.calls()
            if tool == "xcrun" and args[:2] == ["notarytool", "history"]
        ]

    def test_preflight_fails_when_apple_rejects_the_api_key(self):
        self.signed(api=True)
        self.env["MOCK_NOTARY_HISTORY_FAIL"] = "1"
        result = self.run_script("preflight", "developer-id")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Apple rejected the notarization credentials", result.stderr)
        history = self.history()
        self.assertEqual(len(history), 1, self.calls())
        self.assertEqual(history[0][history[0].index("--key-id") + 1], "fixture-key-id")
        self.assertNotIn("fixture-private-key", result.stdout + result.stderr)

    def test_preflight_checks_apple_id_credentials_too(self):
        self.signed()
        result = self.run_script("preflight", "developer-id")
        self.assertEqual(result.returncode, 0, result.stderr)
        history = self.history()
        self.assertEqual(len(history), 1, self.calls())
        self.assertIn("--apple-id", history[0])

    def test_build_stops_before_the_build_command_when_apple_rejects(self):
        self.signed(api=True)
        self.env["MOCK_NOTARY_HISTORY_FAIL"] = "1"
        result = self.run_build()
        self.assertNotEqual(result.returncode, 0)
        tools = [tool for tool, _ in self.calls()]
        self.assertEqual(tools, ["xcrun"], "only the Apple check runs; no build")

    def test_unsigned_preflight_never_contacts_apple(self):
        result = self.run_script("preflight", "unsigned")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.history(), [])


del _Base

if __name__ == "__main__":
    unittest.main()
