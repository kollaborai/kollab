"""Regression tests for partial required-check sets (issue #1794)."""

import importlib.util
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / ".github" / "scripts" / "pr_throughput_kpi.py"

spec = importlib.util.spec_from_file_location("pr_throughput_kpi_partial", SCRIPT)
kpi = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = kpi
spec.loader.exec_module(kpi)


def test_partial_successful_required_checks_are_missing():
    check_runs = [
        {
            "name": "ci/tests",
            "status": "completed",
            "conclusion": "success",
            "completed_at": "2026-11-01T00:01:00Z",
        }
    ]

    assert kpi.first_push_ci(check_runs) is None
