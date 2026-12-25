"""Print searchable spec coverage and reject regexes that accept an empty capture."""

import json
import re

from run import ROOT


def main() -> None:
    errors = []
    print("spec\tstarts_app\tpatterns\tdescription")
    for path in sorted((ROOT / "tests/tmux/specs").glob("*.json")):
        doc = json.loads(path.read_text())
        patterns = 0
        starts = False
        for section in ("setup", "steps", "teardown"):
            for i, step in enumerate(doc.get(section) or []):
                action = step["action"]
                starts |= action == "start_app"
                fields = []
                if action in ("assert_contains", "assert_not_contains", "wait_for"):
                    fields.append("pattern")
                if action == "shell":
                    fields.extend(k for k in ("assert_contains", "assert_not_contains") if step.get(k))
                for field in fields:
                    patterns += 1
                    if re.search(step[field], "", re.IGNORECASE | re.MULTILINE):
                        errors.append(
                            f"{path.name} {section}[{i}].{field} matches empty output. "
                            "Assert a visible result or check the shell command's exit code."
                        )
        print(path.name, int(starts), patterns, " ".join(doc.get("description", "").split()), sep="\t")
    if errors:
        raise SystemExit("\n".join(errors))


if __name__ == "__main__":
    main()
