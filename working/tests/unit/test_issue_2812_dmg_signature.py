"""#2812: signed builds code-sign the dmg before notarizing it and hash it after stapling."""

import importlib.util
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "_apple_signing_harness", ROOT / "desktop/tests/test_apple_signing.py"
)
_harness = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_harness)
_Base = _harness.SigningContractTests


class DmgSignatureTests(unittest.TestCase):
    # Borrow the fixture-tool harness without collecting its 41 tests again.
    setUp = _Base.setUp
    signed = _Base.signed
    run_script = _Base.run_script
    make_dmg = _Base.make_dmg
    calls = _Base.calls

    def test_notarize_dmg_signs_the_image_before_submitting_it(self):
        self.signed(api=True)
        dmg = self.make_dmg()
        result = self.run_script("notarize-dmg", str(dmg))
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.calls()
        identity = "Developer ID Application: Fixture (FIXTURETEAM)"
        sign = [
            index
            for index, (tool, args) in enumerate(calls)
            if tool == "codesign" and "--sign" in args and args[-1] == str(dmg)
        ]
        self.assertEqual(len(sign), 1, calls)
        args = calls[sign[0]][1]
        self.assertEqual(args[args.index("--sign") + 1], identity)
        self.assertIn("--timestamp", args)
        submit = next(
            index
            for index, (tool, args) in enumerate(calls)
            if tool == "xcrun" and args[:2] == ["notarytool", "submit"]
        )
        self.assertLess(sign[0], submit, "the image must be signed before notarization")
        self.assertIn(
            ["security", ["import"]], [[tool, args[:1]] for tool, args in calls]
        )
        self.assertFalse(
            self.state.exists(), "the signing keychain state must be cleaned"
        )
        self.assertNotIn("fixture-p12-password", result.stdout + result.stderr)

    def test_workflow_hashes_the_dmg_after_stapling(self):
        workflow = (ROOT / ".github/workflows/binaries.yml").read_text(encoding="utf-8")
        step = re.search(
            r"- name: Notarize and staple the dmg\n(.*?)\n\n", workflow, re.S
        )
        self.assertIsNotNone(step, "binaries.yml must keep the dmg notarize step")
        body = step.group(1)
        notarize = body.find("sign-macos.sh notarize-dmg")
        rehash = body.find('shasum -a 256 "${base}.dmg" > "${base}.dmg.sha256"')
        self.assertGreater(notarize, 0)
        self.assertGreater(
            rehash, notarize, "stapling rewrites the dmg, so hash it afterwards"
        )


# A TestCase class left in module globals is collected by pytest; drop the borrowed one.
del _Base

if __name__ == "__main__":
    unittest.main()
