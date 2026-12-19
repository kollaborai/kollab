"""Operator-level mutation gate: one AST fault at a time, in an exported HEAD.

Why this exists: a green suite cannot tell you whether a strong-looking test
would still pass if the code it covers were deleted or inverted. Mutation
testing answers exactly that, one operator at a time.

Design notes, all deliberate:

* Each mutant is a single AST node replaced in an exported snapshot, never in
  the developer's tree. Source is restored by discarding the snapshot.
* A mutant earns a kill only when a test that passed on the clean baseline now
  fails. Collection errors, import errors, timeouts and tests that did not run
  are reported as ``invalid`` and excluded from the score, so a broken setup
  cannot inflate it.
* Kills are split into ``assert`` (the test asserted and failed) and ``error``
  (the test raised something else). Both are real detections; the split shows
  how many kills are backed by a real assertion.
* Mutant selection is deterministic: sites are sorted by position and label,
  then sampled evenly to the per-module cap, so two runs compare.

Run from the repository root with Python 3.14::

    python3 scripts/verification/mutation_gate.py discover
    python3 scripts/verification/mutation_gate.py sweep --module hub-delivery
    python3 scripts/verification/mutation_gate.py all --json-out /tmp/m.json
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import tomllib
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# Modules chosen for dense, high-risk logic: hot paths, policy branches,
# protocol boundaries. Each entry names the tests that are supposed to cover it.
CASES: dict[str, dict] = {
    "hub-delivery": {
        "module": "plugins/hub/delivery.py",
        "tests": [
            "tests/unit/test_hub_delivery_policy.py",
            "tests/unit/test_hub_delivery_trace.py",
            "tests/unit/test_issue_2814_mutation_regressions.py",
            "tests/unit/test_issue_2814_mutation_gate.py",
        ],
        "why": "hub routing policy: deliver/reject/quarantine branches",
    },
    "hook-executor": {
        "module": "packages/kollabor-events/src/kollabor_events/executor.py",
        "tests": [
            "tests/unit/test_event_bus.py",
            "tests/unit/test_issue_2814_mutation_regressions.py",
            "tests/unit/test_issue_2814_mutation_gate.py",
        ],
        "why": "hook execution: timeout, retry and error-action logic",
    },
    "hook-registry": {
        "module": "packages/kollabor-events/src/kollabor_events/registry.py",
        "tests": [
            "tests/unit/test_event_bus.py",
            "tests/unit/test_issue_2814_mutation_regressions.py",
            "tests/unit/test_issue_2814_mutation_gate.py",
        ],
        "why": "hook registry: priority ordering and lookup",
    },
    "permissions-bridge": {
        "module": "kollabor/llm/permissions/attach_bridge.py",
        "tests": [
            "tests/unit/test_attach_permission_bridge.py",
            "tests/unit/test_issue_2814_mutation_regressions.py",
            "tests/unit/test_issue_2814_mutation_gate.py",
        ],
        "why": "tool permission bridge: approvals crossing to the vendor",
    },
    "config-loader": {
        "module": "packages/kollabor-config/src/kollabor_config/loader.py",
        "tests": [
            "tests/unit/config/",
            "tests/unit/test_config_extension.py",
            "tests/unit/test_issue_2814_mutation_regressions.py",
            "tests/unit/test_issue_2814_mutation_gate.py",
        ],
        "why": "config loading: layering, validation and fallbacks",
    },
}

CMP_FLIP: dict[type, type] = {
    ast.Eq: ast.NotEq,
    ast.NotEq: ast.Eq,
    ast.Lt: ast.GtE,
    ast.LtE: ast.Gt,
    ast.Gt: ast.LtE,
    ast.GtE: ast.Lt,
    ast.Is: ast.IsNot,
    ast.IsNot: ast.Is,
    ast.In: ast.NotIn,
    ast.NotIn: ast.In,
}


@dataclass(frozen=True)
class Mutant:
    """One operator-level fault at one source site."""

    module: str
    lineno: int
    col: int
    end_lineno: int
    label: str
    old: str
    new: str


def _offsets(source: str) -> list[int]:
    """Byte offsets of each line start, so ast's UTF-8 columns map exactly."""
    lines = source.splitlines(keepends=True)
    out = [0]
    for line in lines:
        out.append(out[-1] + len(line.encode("utf-8")))
    return out


def _positioned(node: ast.AST) -> bool:
    """Module and other synthetic nodes carry no source span."""
    return all(
        getattr(node, attr, None) is not None
        for attr in ("lineno", "col_offset", "end_lineno", "end_col_offset")
    )


def _span(source: str, starts: list[int], node: ast.AST) -> tuple[int, int]:
    start = starts[node.lineno - 1] + node.col_offset
    end = starts[node.end_lineno - 1] + node.end_col_offset
    return start, end


def _expr_replacement(node: ast.AST) -> str:
    """Parenthesised so operator precedence cannot change the neighbours."""
    return f"({ast.unparse(node)})"


def _mutants_for(source: str, module: str) -> list[Mutant]:
    tree = ast.parse(source)
    starts = _offsets(source)
    data = source.encode("utf-8")
    found: list[Mutant] = []

    def add(node: ast.AST, label: str, new_text: str) -> None:
        start, end = _span(source, starts, node)
        old = data[start:end].decode("utf-8")
        if old != new_text:
            found.append(
                Mutant(
                    module,
                    node.lineno,
                    node.col_offset,
                    node.end_lineno,
                    label,
                    old,
                    new_text,
                )
            )

    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            for index, op in enumerate(node.ops):
                flip = CMP_FLIP.get(type(op))
                if flip is None:
                    continue
                clone = ast.Compare(
                    left=node.left,
                    ops=[flip() if i == index else o for i, o in enumerate(node.ops)],
                    comparators=node.comparators,
                )
                ast.copy_location(clone, node)
                add(
                    node,
                    f"cmp:{type(op).__name__}->{flip.__name__}",
                    _expr_replacement(clone),
                )

        elif isinstance(node, ast.BoolOp):
            flip = ast.Or if isinstance(node.op, ast.And) else ast.And
            clone = ast.BoolOp(op=flip(), values=node.values)
            ast.copy_location(clone, node)
            add(
                node,
                f"bool:{type(node.op).__name__}->{flip.__name__}",
                _expr_replacement(clone),
            )

        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            add(node, "not:drop", _expr_replacement(node.operand))

        elif isinstance(node, ast.Constant) and isinstance(node.value, bool):
            add(
                node,
                f"const:{node.value}->{not node.value}",
                _expr_replacement(ast.Constant(value=not node.value)),
            )

        elif (
            isinstance(node, ast.Return)
            and node.value is not None
            and not (isinstance(node.value, ast.Constant) and node.value.value is None)
        ):
            add(node, "return:none", ast.unparse(ast.Return(value=None)))

        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            add(node, "call:remove", "pass")

        elif isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub)):
            flip = ast.Sub if isinstance(node.op, ast.Add) else ast.Add
            clone = ast.BinOp(left=node.left, op=flip(), right=node.right)
            ast.copy_location(clone, node)
            add(
                node,
                f"bin:{type(node.op).__name__}->{flip.__name__}",
                _expr_replacement(clone),
            )

        elif isinstance(node, ast.If):
            add(node.test, "if:negate", f"(not {_expr_replacement(node.test)})")

    found.sort(key=lambda m: (m.lineno, m.col, m.label))
    return found


def sample(mutants: list[Mutant], cap: int) -> list[Mutant]:
    """Evenly spaced deterministic sample, so a rerun picks the same sites."""
    if cap <= 0 or len(mutants) <= cap:
        return mutants
    step = len(mutants) / cap
    return [mutants[int(i * step)] for i in range(cap)]


def path_changed(revision: str, base: str, path: str) -> bool:
    """Return whether ``path`` has any diff, including deletion-only changes."""
    result = subprocess.run(
        ["git", "diff", "--quiet", f"{base}...{revision}", "--", path],
        cwd=ROOT,
        check=False,
    )
    if result.returncode not in (0, 1):
        raise subprocess.CalledProcessError(result.returncode, result.args)
    return result.returncode == 1


def changed_lines(revision: str, base: str, path: str) -> set[int]:
    """Return added/modified line numbers for ``path`` between base and revision."""
    diff = subprocess.run(
        ["git", "diff", "--unified=0", f"{base}...{revision}", "--", path],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    lines: set[int] = set()
    for match in re.finditer(
        r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", diff, re.MULTILINE
    ):
        start = int(match.group(1))
        count = int(match.group(2) or "1")
        lines.update(range(start, start + count))
    return lines


def apply_mutant(source: str, mutant: Mutant) -> str:
    tree = ast.parse(source)
    starts = _offsets(source)
    data = source.encode("utf-8")
    for node in ast.walk(tree):
        if not _positioned(node):
            continue
        start, end = _span(source, starts, node)
        if node.lineno == mutant.lineno and node.col_offset == mutant.col:
            if data[start:end].decode("utf-8") == mutant.old:
                return (data[:start] + mutant.new.encode("utf-8") + data[end:]).decode(
                    "utf-8"
                )
    raise RuntimeError(f"site moved: {mutant.module}:{mutant.lineno}:{mutant.col}")


@contextmanager
def snapshot(revision: str, extra: list[Path] | None = None):
    """Exported HEAD in a temp dir. The developer's tree is never touched."""
    with tempfile.TemporaryDirectory(prefix="kmg-") as tmp:
        root = Path(tmp).resolve()
        with tempfile.TemporaryFile() as archive:
            subprocess.run(
                ["git", "archive", revision], cwd=ROOT, stdout=archive, check=True
            )
            archive.seek(0)
            with tarfile.open(fileobj=archive) as files:
                files.extractall(root, filter="data")
        for path in extra or []:
            target = root / path.relative_to(ROOT)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(path.read_bytes())
        yield root


def _terminate_process_tree(process: subprocess.Popen) -> None:
    """Stop pytest and descendants, then reap the process before returning."""
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                check=False,
                capture_output=True,
                text=True,
            )
        except OSError:
            process.terminate()
        try:
            process.communicate(timeout=1)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
        return

    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        process.communicate(timeout=1)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.communicate()


def run(
    root: Path, targets: list[str], *, timeout: int = 300
) -> tuple[float, dict[str, tuple[str, str]], int]:
    """Run pytest in an isolated HOME. Returns (seconds, {test: (kind, message)}, count)."""
    with tempfile.TemporaryDirectory(prefix="kmg-home-") as home:
        report = Path(home) / "report.xml"
        config = tomllib.loads((root / "pyproject.toml").read_text())
        paths = config["tool"]["pytest"]["ini_options"]["pythonpath"]
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(("KOLLAB_", "MCP_", "PYTEST_"))
        }
        env.update(
            HOME=home,
            USERPROFILE=home,
            KOLLAB_PROJECT_ROOT=home,
            KOLLAB_NO_KEYRING="1",
            KOLLAB_PICKER_WARM="0",
            PYTHONPATH=os.pathsep.join(str(root / p) for p in paths),
            PYTHONDONTWRITEBYTECODE="1",
        )
        command = [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "--tb=short",
            "--junitxml",
            str(report),
            *targets,
        ]
        started = time.perf_counter()
        process_options = (
            {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
            if os.name == "nt"
            else {"start_new_session": True}
        )
        process = subprocess.Popen(
            command,
            cwd=root,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            **process_options,
        )
        try:
            stdout, stderr = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            _terminate_process_tree(process)
            return (
                float(timeout),
                {"<timeout>": ("error", f"timed out after {timeout}s")},
                0,
            )
        duration = time.perf_counter() - started
        if not report.exists():
            return (
                duration,
                {"<no-report>": ("error", (stdout + stderr)[-2000:])},
                0,
            )
        cases = ET.parse(report).findall(".//testcase")
        outcomes: dict[str, tuple[str, str]] = {}
        for case in cases:
            name = f"{case.attrib.get('classname', '')}::{case.attrib.get('name', '')}"
            if case.find("error") is not None:
                outcomes[name] = ("error", case.find("error").get("message", "")[:400])
            elif case.find("failure") is not None:
                outcomes[name] = (
                    "failure",
                    case.find("failure").get("message", "")[:400],
                )
            elif case.find("skipped") is not None:
                outcomes[name] = (
                    "skipped",
                    case.find("skipped").get("message", "")[:400],
                )
            else:
                outcomes[name] = ("passed", "")
        has_test_failures = any(kind == "failure" for kind, _ in outcomes.values())
        if process.returncode not in (0, 1) or (
            process.returncode == 1 and not has_test_failures
        ):
            outcomes["<pytest-exit>"] = (
                "error",
                f"pytest exited with status {process.returncode}",
            )
        return duration, outcomes, len(cases)


def classify(
    baseline: dict[str, tuple[str, str]],
    outcomes: dict[str, tuple[str, str]],
    count: int,
    baseline_count: int,
) -> tuple[str, str]:
    """Count pass-to-fail detections; collection and skip drift is invalid."""
    if (
        count == 0
        or count != baseline_count
        or set(outcomes) != set(baseline)
        or any(kind == "error" for kind, _ in outcomes.values())
    ):
        return "invalid", ""
    if any(
        (baseline[name][0] == "skipped") != (kind == "skipped")
        for name, (kind, _) in outcomes.items()
    ):
        return "invalid", ""
    killed = {
        name: message
        for name, (kind, message) in outcomes.items()
        if kind == "failure" and baseline[name][0] == "passed"
    }
    if not killed:
        return "survived", ""
    assert_like = [
        message
        for message in killed.values()
        if message.startswith(("AssertionError", "assert ", "Failed: DID NOT RAISE"))
    ]
    return "killed", ("assert" if assert_like else "error")


def gate_violations(
    reports: list[dict], min_score: float, changed_lines_only: bool
) -> list[str]:
    """Return per-module gate failures; invalid mutants always block."""
    violations = []
    for report in reports:
        name = report["name"]
        eligible = report["eligible_total"]
        if report["invalid"]:
            violations.append(f"{name}: {report['invalid']} invalid mutant(s)")
        if not eligible:
            if not changed_lines_only:
                violations.append(f"{name}: no eligible mutants were measured")
            continue
        denominator = report["killed"] + report["survived"]
        if not denominator:
            violations.append(f"{name}: no valid mutants were scored")
            continue
        score = 100 * report["killed"] / denominator
        if score < min_score:
            violations.append(
                f"{name}: {score:.1f}% is below the {min_score:.1f}% minimum"
            )
    return violations


def sweep(
    name: str,
    cap: int,
    revision: str,
    changed_since: str | None = None,
    focus_lines: set[int] | None = None,
    exclude_issue_tests: bool = False,
) -> dict:
    case = CASES[name]
    module = case["module"]
    file_changed = (
        path_changed(revision, changed_since, module) if changed_since else False
    )
    test_targets = [
        target
        for target in case["tests"]
        if not (
            exclude_issue_tests and Path(target).name.startswith("test_issue_2814_")
        )
    ]
    extra = [ROOT / module, ROOT / "scripts/verification/mutation_gate.py"]
    # Export local test additions/edits alongside the selected module so an
    # in-progress PR can score tests that are not yet present in HEAD.
    extra.extend(
        path
        for target in test_targets
        if (path := ROOT / target).is_file() and path not in extra
    )
    with snapshot(revision, extra) as root:
        source = (root / module).read_text()
        generated = _mutants_for(source, module)
        eligible = generated
        if changed_since:
            lines = changed_lines(revision, changed_since, module)
            eligible = [
                mutant
                for mutant in eligible
                if any(mutant.lineno <= line <= mutant.end_lineno for line in lines)
            ]
        if focus_lines:
            eligible = [mutant for mutant in eligible if mutant.lineno in focus_lines]
        mutants = sample(eligible, cap)
        if not mutants:
            return {
                "name": name,
                "module": module,
                "why": case["why"],
                "tests": test_targets,
                "baseline_tests": 0,
                "baseline_seconds": 0.0,
                "generated_total": len(generated),
                "changed_since": changed_since,
                "eligible_total": len(eligible),
                "total": 0,
                "killed": 0,
                "killed_assert": 0,
                "killed_error": 0,
                "survived": 0,
                "invalid": int(file_changed),
                "reason": (
                    "changed source has no eligible mutation sites"
                    if file_changed
                    else "no changed mutation sites"
                ),
                "score": 0.0,
                "wall_seconds": 0.0,
                "results": [],
            }
        started = time.perf_counter()
        _, baseline_outcomes, baseline_count = run(root, test_targets)
        baseline_seconds = time.perf_counter() - started
        baseline_failures = {
            n: m for n, (k, m) in baseline_outcomes.items() if k == "failure"
        }
        if (
            not baseline_count
            or baseline_failures
            or any(k == "error" for k, _ in baseline_outcomes.values())
        ):
            raise RuntimeError(
                f"Red baseline for {name}: {baseline_failures or baseline_outcomes}"
            )

        results = []
        for index, mutant in enumerate(mutants, 1):
            (root / module).write_text(apply_mutant(source, mutant))
            try:
                seconds, outcomes, count = run(root, test_targets)
            finally:
                (root / module).write_text(source)
            collection_changed = count != baseline_count or set(outcomes) != set(
                baseline_outcomes
            )
            verdict, kill_kind = classify(
                baseline_outcomes, outcomes, count, baseline_count
            )
            results.append(
                {
                    **asdict(mutant),
                    "verdict": verdict,
                    "kill_kind": kill_kind,
                    "seconds": round(seconds, 3),
                    "collection_changed": collection_changed,
                }
            )
            print(
                f"{name}\t{index}/{len(mutants)}\t{mutant.label}\t"
                f"{mutant.module}:{mutant.lineno}\t{verdict}{'/' + kill_kind if kill_kind else ''}",
                flush=True,
            )

    total = len(results)
    killed = sum(1 for r in results if r["verdict"] == "killed")
    survived = sum(1 for r in results if r["verdict"] == "survived")
    invalid = sum(1 for r in results if r["verdict"] == "invalid")
    return {
        "name": name,
        "module": module,
        "why": case["why"],
        "tests": test_targets,
        "baseline_tests": baseline_count,
        "baseline_seconds": round(baseline_seconds, 3),
        "generated_total": len(generated),
        "changed_since": changed_since,
        "eligible_total": len(eligible),
        "total": total,
        "killed": killed,
        "killed_assert": sum(1 for r in results if r["kill_kind"] == "assert"),
        "killed_error": sum(1 for r in results if r["kill_kind"] == "error"),
        "survived": survived,
        "invalid": invalid,
        "score": round(killed / (killed + survived), 4) if killed + survived else 0.0,
        "wall_seconds": round(sum(r["seconds"] for r in results) + baseline_seconds, 2),
        "results": results,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("command", choices=["discover", "sweep", "all"])
    parser.add_argument("--module", choices=sorted(CASES), action="append")
    parser.add_argument(
        "--cap", type=int, default=40, help="mutants per module (0 = all)"
    )
    parser.add_argument(
        "--min-score",
        type=float,
        default=100.0,
        help="minimum killed percentage required in every measured module (default: 100)",
    )
    parser.add_argument("--revision", default="HEAD")
    parser.add_argument(
        "--changed-since", help="only mutate added/modified lines since this ref"
    )
    parser.add_argument(
        "--focus-lines",
        help="comma-separated target source line numbers (single-module sweep)",
    )
    parser.add_argument(
        "--exclude-issue-tests",
        action="store_true",
        help="score only pre-existing tests (mutation-test control)",
    )
    parser.add_argument("--json-out", type=Path)
    args = parser.parse_args()

    names = args.module or sorted(CASES)
    if args.cap < 0:
        parser.error("--cap must be 0 or greater")
    if not 0 <= args.min_score <= 100:
        parser.error("--min-score must be between 0 and 100")
    if args.command != "discover" and args.changed_since and args.focus_lines:
        parser.error("--focus-lines cannot be combined with --changed-since")
    if args.command != "discover" and args.changed_since and args.cap != 0:
        parser.error(
            "--changed-since requires --cap 0 to score every changed-line mutant"
        )

    if args.command == "discover":
        for name in names:
            case = CASES[name]
            source = (ROOT / case["module"]).read_text()
            mutants = _mutants_for(source, case["module"])
            labels: dict[str, int] = {}
            for mutant in mutants:
                labels[mutant.label] = labels.get(mutant.label, 0) + 1
            print(f"{name}\t{case['module']}\t{len(mutants)} mutants\t{labels}")
        return

    focus_lines = (
        {int(value) for value in args.focus_lines.split(",")}
        if args.focus_lines
        else None
    )
    if focus_lines and len(names) != 1:
        parser.error("--focus-lines requires exactly one --module")
    reports = [
        sweep(
            name,
            args.cap,
            args.revision,
            args.changed_since,
            focus_lines,
            args.exclude_issue_tests,
        )
        for name in names
    ]

    print("\n=== summary ===")
    for report in reports:
        print(
            f"{report['name']}\t{report['killed']}/{report['killed'] + report['survived']} killed\t"
            f"score {report['score']:.1%}\tassert-kills {report['killed_assert']}\t"
            f"survived {report['survived']}\tinvalid {report['invalid']}\t{report['wall_seconds']}s"
        )
    if args.json_out:
        args.json_out.write_text(json.dumps(reports, indent=2))
        print(f"wrote {args.json_out}")

    violations = gate_violations(reports, args.min_score, bool(args.changed_since))
    if violations:
        print("\n=== gate failed ===")
        for violation in violations:
            print(f"- {violation}")
        raise SystemExit(1)
    if args.changed_since and not any(report["eligible_total"] for report in reports):
        print("gate passed: no changed mutation sites in the selected modules")
    else:
        print(f"gate passed: every measured module meets {args.min_score:.1f}%")


if __name__ == "__main__":
    main()
