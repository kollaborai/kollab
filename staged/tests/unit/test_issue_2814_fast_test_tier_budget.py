from __future__ import annotations

import json
from pathlib import Path

from scripts import fast_test_tier


def test_local_run_stops_when_graph_analysis_exhausts_budget(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    root = tmp_path / "repo"
    (root / "kollab").mkdir(parents=True)
    (root / "kollab" / "service.py").write_text("def value(): return 1\n")
    (root / "tests" / "unit").mkdir(parents=True)
    (root / "tests" / "unit" / "test_service.py").write_text(
        "from kollab.service import value\n"
    )
    history = {
        "schema_version": fast_test_tier._HISTORY_SCHEMA,
        "source_to_tests": {"kollab/service.py": []},
    }
    (root / "history.json").write_text(json.dumps(history))

    def expired_analysis(_root: Path, *, deadline: float | None = None):
        assert deadline is not None
        raise TimeoutError("analysis budget expired")

    monkeypatch.setattr(fast_test_tier, "build_import_graph", expired_analysis)

    result = fast_test_tier.main(
        [
            "--root",
            str(root),
            "--files",
            "kollab/service.py",
            "--history-index",
            "history.json",
            "--tier",
            "local",
            "--budget-seconds",
            "0.1",
            "--run",
        ]
    )

    assert result == 124
    assert "Local tier incomplete" in capsys.readouterr().out
