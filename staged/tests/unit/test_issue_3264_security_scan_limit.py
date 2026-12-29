"""#3264: a slow runner must not cut the required secret scan off before it reports a result."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def _scan_job():
    workflow = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())
    return workflow["jobs"]["security-scan"]


def test_the_scan_has_time_for_a_slow_runner():
    # Passing runs took up to 598 seconds on 2026-12-23 and 28.9 minutes on 2026-12-28 (#3792): the history grows
    # with every branch.
    assert _scan_job()["timeout-minutes"] >= 60


def test_the_scan_still_reads_the_whole_history():
    steps = _scan_job()["steps"]
    checkout = next(s for s in steps if s.get("uses", "").startswith("actions/checkout@"))
    assert checkout["with"]["fetch-depth"] == 0
    scan = next(s for s in steps if s.get("name") == "Run Gitleaks")
    assert scan["run"].strip() == "gitleaks detect --source . --redact --verbose"
    assert not scan.get("continue-on-error")
