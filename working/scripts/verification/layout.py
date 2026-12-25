"""Grade proposed issue paths, or validate newly added unit tests against a PR base."""

import argparse
import re
import subprocess
from pathlib import PurePosixPath


def matches(path: str, issue: int) -> bool:
    item = PurePosixPath(path)
    return (
        item.is_relative_to("tests/unit")
        and ".." not in item.parts
        and re.fullmatch(rf"test_issue_{issue}_[a-zA-Z0-9_]+\.py", item.name) is not None
    )


def check(base: str, issues: list[int], head: str) -> None:
    paths = (
        subprocess.check_output(
            ["git", "diff", "--name-only", "-z", "--diff-filter=A", f"{base}...{head}", "--", "tests/unit"]
        )
        .decode()
        .split("\0")
    )
    wrong = [
        path
        for path in paths
        if PurePosixPath(path).match("test_*.py") and not any(matches(path, issue) for issue in issues)
    ]
    if wrong:
        raise SystemExit(f"Name new unit files test_issue_<N>_<topic>.py for {issues}: {wrong}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base")
    parser.add_argument("issues", type=int, nargs="+")
    parser.add_argument("--head", default="HEAD")
    args = parser.parse_args()
    check(args.base, args.issues, args.head)
