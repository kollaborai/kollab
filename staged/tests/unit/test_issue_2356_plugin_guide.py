"""Keep the user plugin guide discoverable and covering its trust model."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_plugin_guide_is_linked_and_covers_user_workflows():
    guide_path = ROOT / "docs/features/plugins.md"
    assert guide_path.is_file(), "User-facing plugin guide is missing"
    guide = guide_path.read_text()
    readme = (ROOT / "README.md").read_text()
    assert "docs/features/plugins.md" in readme
    for topic in (
        "kollab plugin add",
        "Settings → Plugins",
        "agents:unattended",
        "secret:<NAME>",
        "run:<programs>",
        "net:<hosts>",
        "files:<paths>",
        "not a sandbox",
        "secret store",
        "Agent Runs",
    ):
        assert topic in guide, topic
