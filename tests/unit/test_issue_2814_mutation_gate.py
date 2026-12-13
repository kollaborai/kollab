"""Tests that the mutation runner enforces its per-module score policy."""

import subprocess
import sys
from pathlib import Path

from scripts.verification.mutation_gate import gate_violations


def report(
    name: str,
    *,
    killed: int,
    survived: int,
    invalid: int = 0,
    eligible: int | None = None,
) -> dict:
    return {
        "name": name,
        "killed": killed,
        "survived": survived,
        "invalid": invalid,
        "eligible_total": eligible if eligible is not None else killed + survived,
    }


def test_gate_fails_a_module_with_survivors_at_full_score_threshold():
    failures = gate_violations(
        [report("hub-delivery", killed=0, survived=1)],
        min_score=100,
        changed_lines_only=False,
    )

    assert failures == ["hub-delivery: 0.0% is below the 100.0% minimum"]


def test_gate_applies_the_threshold_to_each_module_not_the_aggregate():
    failures = gate_violations(
        [
            report("healthy", killed=10, survived=0),
            report("weak", killed=1, survived=1),
        ],
        min_score=75,
        changed_lines_only=False,
    )

    assert failures == ["weak: 50.0% is below the 75.0% minimum"]


def test_invalid_mutants_block_even_when_score_threshold_is_zero():
    failures = gate_violations(
        [report("config-loader", killed=1, survived=0, invalid=1)],
        min_score=0,
        changed_lines_only=True,
    )

    assert failures == ["config-loader: 1 invalid mutant(s)"]


def test_no_changed_mutation_sites_are_exempt_only_for_changed_line_gate():
    empty = report("hook-executor", killed=0, survived=0, eligible=0)

    assert gate_violations([empty], min_score=100, changed_lines_only=True) == []
    assert gate_violations([empty], min_score=100, changed_lines_only=False) == [
        "hook-executor: no eligible mutants were measured"
    ]


def test_cli_rejects_focus_lines_with_changed_line_gating():
    runner = (
        Path(__file__).resolve().parents[2] / "scripts/verification/mutation_gate.py"
    )
    result = subprocess.run(
        [
            sys.executable,
            str(runner),
            "sweep",
            "--module",
            "hub-delivery",
            "--changed-since",
            "HEAD",
            "--cap",
            "0",
            "--focus-lines",
            "11",
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 2
    assert "--focus-lines cannot be combined with --changed-since" in result.stderr
