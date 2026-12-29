"""Offline, disposable regression experiments. Run from any directory with Python 3.14."""

import argparse
import os
import statistics
import subprocess
import sys
import tarfile
import tempfile
import time
import tomllib
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = "fb1e4c91cf807ae077451a54251eb7fdccbb70c0"
FIX = "45f7ad2c80db206054b052d09f1764918c84ec5b"
READY = "tests/unit/test_hub_socket_readiness.py"
NEW = "tests/unit/test_issue_2794_delivery_contracts.py"
POST = "test_session_post_never_starts_a_local_daemon_for_a_remote_name"


@contextmanager
def snapshot(revision: str):
    """Never swap source or import cached bytecode in the developer's tree."""
    with tempfile.TemporaryDirectory(prefix="kvr-") as tmp:
        root = Path(tmp).resolve()
        with tempfile.TemporaryFile() as archive:
            subprocess.run(["git", "archive", revision], cwd=ROOT, stdout=archive, check=True)
            archive.seek(0)
            with tarfile.open(fileobj=archive) as files:
                files.extractall(root, filter="data")
        (root / NEW).write_bytes((ROOT / NEW).read_bytes())
        yield root


def run(root: Path, *targets: str, expected_error: str | None = None) -> tuple[float, dict[str, str], int]:
    """Count assertions and explicitly predicted exceptions only. A broken test setup cannot earn a kill."""
    with tempfile.TemporaryDirectory(prefix="khome-") as home:
        report = Path(home) / "report.xml"
        config = tomllib.loads((root / "pyproject.toml").read_text())
        paths = config["tool"]["pytest"]["ini_options"]["pythonpath"]
        env = dict(
            os.environ,
            HOME=home,
            USERPROFILE=home,
            KOLLAB_PROJECT_ROOT=home,
            KOLLAB_NO_KEYRING="1",
            KOLLAB_PICKER_WARM="0",
            PYTHONPATH=os.pathsep.join(str(root / p) for p in paths),
            PYTHONDONTWRITEBYTECODE="1",
            PYTEST_ADDOPTS="",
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
        result = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True, timeout=120)
        duration = time.perf_counter() - started
        if result.returncode not in (0, 1) or not report.exists():
            raise RuntimeError(result.stdout + result.stderr)
        cases = ET.parse(report).findall(".//testcase")
        failed = {}
        for case in cases:
            failure = case.find("failure")
            if case.find("error") is not None or case.find("skipped") is not None:
                raise RuntimeError(f"Invalid run: {case.attrib}\n{result.stdout}")
            if failure is not None:
                message = failure.get("message", "")
                if message != expected_error and not message.startswith(
                    ("AssertionError", "assert ", "Failed: DID NOT RAISE")
                ):
                    raise RuntimeError(result.stdout)
                failed[case.attrib["name"]] = failure.get("message", "")
        if not cases or bool(result.returncode) != bool(failed):
            raise RuntimeError(result.stdout + result.stderr)
        return duration, failed, len(cases)


def replay() -> None:
    for ref in (FIX + "^1", FIX):
        with snapshot(ref) as root:
            _, failures, count = run(root, f"{NEW}::{POST}")
            print(ref, failures or "pass", flush=True)
            if (
                count != 1
                or (ref == FIX and failures)
                or (ref != FIX and "(200, ['blue@my mac'])" not in failures.get(POST, ""))
            ):
                raise RuntimeError("Expected the #2311 local start only on the parent")


def benchmark(all_changed: bool = False) -> None:
    """Time the changed-file loop including collection, one clean child per observation."""
    values = {"before": [], "after": []}
    with snapshot(BASE) as root:
        role = "tests/unit/test_issue_2606_role_evals.py"
        changed = [READY, role, "scripts/role_evals.py"] if all_changed else [READY]
        before = {f: (root / f).read_bytes() for f in changed}
        after = {f: (ROOT / f).read_bytes() for f in changed}
        existing = [READY, role] if all_changed else [READY]
        for i in range(5):
            for arm, content, targets in (
                ("before", before, existing),
                ("after", after, [*existing, NEW]),
            ):
                for path, data in content.items():
                    (root / path).write_bytes(data)
                elapsed, failures, count = run(root, *targets)
                if failures:
                    raise RuntimeError(failures)
                values[arm].append(elapsed)
                print(f"{arm}\t{i + 1}\t{count}\t{elapsed:.4f}", flush=True)
    for arm, sample in values.items():
        print(f"{arm} median {statistics.median(sample):.4f}s range {min(sample):.4f}..{max(sample):.4f}s")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("experiment", choices=["replay", "benchmark", "changed"])
    args = parser.parse_args()
    if args.experiment == "replay":
        replay()
    else:
        benchmark(all_changed=args.experiment == "changed")
