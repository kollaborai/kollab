"""Regression coverage for one changelog entry per fragment (#3911)."""

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "changelog.py"
spec = importlib.util.spec_from_file_location("changelog_3911", SCRIPT)
changelog = importlib.util.module_from_spec(spec)
spec.loader.exec_module(changelog)


def test_check_reports_entry_count_and_next_filename(tmp_path, capsys):
    (tmp_path / "changes").mkdir()
    (tmp_path / "changes/1.fixed.md").write_text("- One (#1).\n- Two (#1).\n", encoding="utf-8")

    assert changelog.main(["check"], root=tmp_path) == 1
    assert "changes/1.fixed.md: holds 2 entries" in capsys.readouterr().err
    assert "changes/1-2.fixed.md" in changelog.problems(tmp_path)[0]


def test_check_accepts_multiline_entry_with_indented_list(tmp_path):
    (tmp_path / "changes").mkdir()
    (tmp_path / "changes/1.fixed.md").write_text(
        "- One (#1).\n  Continuation.\n  - Nested item.\n", encoding="utf-8"
    )

    assert changelog.main(["check"], root=tmp_path) == 0


def test_build_refuses_multiple_entries_without_writing(tmp_path):
    (tmp_path / "changes").mkdir()
    (tmp_path / "kollabor/updates").mkdir(parents=True)
    original = "# Changelog\n\n## [Unreleased]\n"
    for copy in changelog.COPIES:
        (tmp_path / copy).write_text(original, encoding="utf-8")
    fragment = tmp_path / "changes/1.fixed.md"
    contents = "- One (#1).\n- Two (#1).\n"
    fragment.write_text(contents, encoding="utf-8")

    with pytest.raises(SystemExit, match="holds 2 entries"):
        changelog.main(["build"], root=tmp_path)
    assert fragment.read_text(encoding="utf-8") == contents
    for copy in changelog.COPIES:
        assert (tmp_path / copy).read_text(encoding="utf-8") == original


def test_check_suggests_next_available_number_for_numbered_fragment(tmp_path, capsys):
    (tmp_path / "changes").mkdir()
    (tmp_path / "changes/835-2.fixed.md").write_text("- One\n- Two\n- Three\n", encoding="utf-8")
    (tmp_path / "changes/835-3.fixed.md").write_text("- Existing\n", encoding="utf-8")

    assert changelog.main(["check"], root=tmp_path) == 1
    error = capsys.readouterr().err
    assert "holds 3 entries" in error
    assert "changes/835-4.fixed.md" in error
