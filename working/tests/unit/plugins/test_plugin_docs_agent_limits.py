"""The spec describes agent-run limits as built; no leftover "not built" wording."""

from pathlib import Path

SPEC = (Path(__file__).resolve().parents[3] / "docs/specs/plugins.md").read_text(encoding="utf-8")


def test_no_leftover_unimplemented_wording():
    for claim in (
        "After agent-run support ships",
        "The current engine has no plugin agent run path",
        "daemon does not enforce them yet",
        "raises `NotImplementedError`",
    ):
        assert claim not in SPEC


def test_the_limits_are_described():
    assert "Limits are enforced by the daemon on every provider request" in SPEC
    assert "At most `max_concurrent_runs` (default 4)" in SPEC
