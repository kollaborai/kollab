"""Regression coverage for strict fast-tier history schema validation."""

from __future__ import annotations

import json
from pathlib import Path

from scripts import fast_test_tier


def test_boolean_schema_version_forces_full_suite(
    tmp_path: Path, capsys
) -> None:
    root = tmp_path
    (root / "kollab").mkdir()
    (root / "tests/unit").mkdir(parents=True)
    (root / "kollab/service.py").write_text("def parse(value): return value\n")
    (root / "tests/unit/test_unrelated.py").write_text(
        "def test_unrelated(): assert True\n"
    )
    (root / "tests/unit/test_service.py").write_text(
        "from kollab.service import parse\ndef test_parse(): assert parse('x') == 'x'\n"
    )
    history = root / "history.json"
    history.write_text(
        json.dumps({"schema_version": True, "source_to_tests": {}})
    )

    result = fast_test_tier.main(
        [
            "--root",
            str(root),
            "--files",
            "kollab/service.py",
            "--history-index",
            str(history),
            "--tier",
            "pre-push",
        ]
    )
    output = capsys.readouterr().out

    assert result == 0
    assert "Full unit suite fallback" in output
    assert "Selected test files: 2" in output
