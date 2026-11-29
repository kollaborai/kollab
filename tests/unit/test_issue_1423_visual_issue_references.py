from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
VISUAL_TESTS = (
    ROOT / "tests/visual/test_text_wrapping_indentation.py",
    ROOT / "tests/visual/test_text_wrapping_fixed.py",
)


def test_text_wrapping_visual_tests_point_to_source_issue() -> None:
    for path in VISUAL_TESTS:
        content = path.read_text()
        assert "Issue: #1306" in content
        assert "known_issues/active/2026-01-17-text-wrapping-indentation-bug.md" not in content
