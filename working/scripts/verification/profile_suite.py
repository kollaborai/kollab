"""Recompute timing concentration and source heuristics from raw pytest JUnit and Git."""

import argparse
import ast
import io
import re
import subprocess
import tarfile
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

from run import ROOT


def inventory(ref: str) -> dict[str, str]:
    result = {}
    counts = Counter()
    raw = subprocess.check_output(["git", "archive", ref, "tests/unit"], cwd=ROOT)
    with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
        for member in archive:
            path = Path(member.name)
            if not path.match("test_*.py"):
                continue
            result[".".join(path.with_suffix("").parts)] = member.name
            tree = ast.parse(archive.extractfile(member).read())
            calls_sleep = False
            for fn in ast.walk(tree):
                if not isinstance(fn, (ast.AsyncFunctionDef, ast.FunctionDef)) or not fn.name.startswith("test"):
                    continue
                nodes = list(ast.walk(fn))
                checks = [n for n in nodes if isinstance(n, ast.Assert)]
                calls = [ast.unparse(n.func).split(".")[-1] for n in nodes if isinstance(n, ast.Call)]
                checks.extend(c for c in calls if c.startswith("assert") or c in ("raises", "fail", "warns"))
                counts["functions"] += 1
                counts["no_direct_check"] += not checks
                counts["one_check"] += len(checks) == 1
                counts["short"] += len(fn.body) <= 2
                counts["four_mocks"] += sum(c in {"Mock", "MagicMock", "AsyncMock", "patch"} for c in calls) >= 4
                counts["sleep"] += "sleep" in calls
                calls_sleep |= "sleep" in calls
            counts["sleep_files"] += calls_sleep
    print("files", len(result), dict(counts))
    return result


def summarize(report: Path, ref: str) -> None:
    names = inventory(ref)
    times = []
    files = Counter()
    areas = Counter()
    cases = Counter()
    for test in ET.parse(report).findall(".//testcase"):
        name = test.attrib["classname"]
        while name and name not in names:
            name = name.rpartition(".")[0]
        if not name:
            raise ValueError(f"Unmatched case {test.attrib}. Check --ref.")
        path = names[name]
        elapsed = float(test.attrib["time"])
        files[path] += elapsed
        times.append(elapsed)
        for label, pattern in [
            ("issue", r"/test_issue_\d+_"),
            ("network", r"network|relay|connect|mesh"),
            ("hub", r"hub|messag"),
            ("engine", r"engine"),
            ("providers", r"llm|provider"),
            ("tools", r"tool|shell|code_service"),
            ("plugins", r"plugin|config|command"),
            ("process", r"release|workflow|/test_ci_|pr_gate"),
            ("terminal", r"tui|terminal"),
        ]:
            if re.search(pattern, path):
                cases[label] += 1
                areas[label] += elapsed
    total = sum(times)
    if not total:
        raise ValueError("Missing test durations")
    print("cases", len(times), "files", len(files), "summed seconds", round(total, 3))
    for label, subset in [
        ("<10ms", [t for t in times if t < 0.01]),
        (">100ms", [t for t in times if t > 0.1]),
        (">=1s", [t for t in times if t >= 1]),
        ("top files", [t for _, t in files.most_common(100)]),
    ]:
        print(label, len(subset), f"{sum(subset) / total:.2%} time")
    for label in cases:
        print(label, cases[label], round(areas[label], 2))
    for path, seconds in files.most_common(10):
        print(path, round(seconds, 2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--ref", default="HEAD")
    args = parser.parse_args()
    summarize(args.report, args.ref)
