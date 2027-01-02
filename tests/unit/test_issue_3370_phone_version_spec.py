from pathlib import Path


def test_phone_version_spec_matches_the_old_host_screen():
    spec = (Path(__file__).resolve().parents[2] / "docs/specs/issue-2150-phone-version-handshake.md").read_text()

    assert "Open Kollab on your computer and press Update" in spec
    assert "Below it is the button **Try Again**." in spec
    assert "phone screen names no command" in spec
    assert "older host has no version fields" in spec
    assert "then it is API 0" in spec
    assert "computer-too-old screen." in spec
    assert "/upgrade" not in spec
