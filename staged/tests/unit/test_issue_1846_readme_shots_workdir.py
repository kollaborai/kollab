"""The screenshot runner must preserve a caller's non-empty work directory."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "readme_shots" / "run.py"
SPEC = importlib.util.spec_from_file_location("readme_shots_run", SCRIPT)
RUNNER = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = RUNNER
SPEC.loader.exec_module(RUNNER)


def test_nonempty_work_directory_is_not_erased(monkeypatch, tmp_path):
    work = tmp_path / "work"
    protected = work / "home" / "notes.txt"
    protected.parent.mkdir(parents=True)
    protected.write_text("keep this", encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        ["run.py", "--out", str(tmp_path / "out"), "--work", str(work)],
    )
    monkeypatch.setattr(
        RUNNER.subprocess,
        "run",
        lambda *args, **kwargs: (_ for _ in ()).throw(SystemExit("setup reached")),
    )

    with pytest.raises(SystemExit):
        RUNNER.main()

    assert protected.read_text(encoding="utf-8") == "keep this"
