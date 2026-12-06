"""Tests for required-check first-push CI results (issue #1794)."""

import importlib.util
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / ".github" / "scripts" / "pr_throughput_kpi.py"


def _load():
    spec = importlib.util.spec_from_file_location("pr_throughput_kpi", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    # dataclasses resolves its module through sys.modules at class creation.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


kpi = _load()


def _run(name, conclusion, completed_at, status="completed"):
    return {
        "name": name,
        "status": status,
        "conclusion": conclusion,
        "completed_at": completed_at,
    }


def test_required_success_ignores_non_required_failure():
    check_runs = [
        _run("ci/tests", "success", "2026-11-01T00:01:00Z"),
        _run("ci/standards-check", "success", "2026-11-01T00:02:00Z"),
        _run("ci/security-scan", "success", "2026-11-01T00:03:00Z"),
        _run("dod/ready-for-review", "failure", "2026-11-01T00:04:00Z"),
    ]

    assert kpi.first_push_ci(check_runs) == "pass"


def test_required_failure_fails():
    check_runs = [
        _run("ci/tests", "failure", "2026-11-01T00:01:00Z"),
        _run("ci/standards-check", "success", "2026-11-01T00:02:00Z"),
        _run("ci/security-scan", "success", "2026-11-01T00:03:00Z"),
    ]

    assert kpi.first_push_ci(check_runs) == "fail"


def test_required_cancelled_is_missing():
    check_runs = [
        _run("ci/tests", "success", "2026-11-01T00:01:00Z"),
        _run("ci/standards-check", "cancelled", "2026-11-01T00:02:00Z"),
        _run("ci/security-scan", "success", "2026-11-01T00:03:00Z"),
    ]

    assert kpi.first_push_ci(check_runs) is None


def test_non_required_runs_are_missing():
    check_runs = [
        _run("dod/ready-for-review", "success", "2026-11-01T00:01:00Z"),
    ]

    assert kpi.first_push_ci(check_runs) is None


def test_latest_completed_rerun_supersedes_failure():
    check_runs = [
        _run("ci/tests", "failure", "2026-11-01T00:01:00Z"),
        _run("ci/tests", "success", "2026-11-01T00:05:00Z"),
        _run("ci/standards-check", "success", "2026-11-01T00:02:00Z"),
        _run("ci/security-scan", "success", "2026-11-01T00:03:00Z"),
    ]

    assert kpi.first_push_ci(check_runs) == "pass"


def test_incomplete_required_run_is_missing():
    check_runs = [
        _run("ci/tests", "success", "2026-11-01T00:01:00Z"),
        _run("ci/standards-check", None, None, status="in_progress"),
        _run("ci/security-scan", "success", "2026-11-01T00:03:00Z"),
    ]

    assert kpi.first_push_ci(check_runs) is None
