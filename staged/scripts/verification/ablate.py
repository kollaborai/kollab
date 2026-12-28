"""Small local filename probe. No tools, history or generated-code execution.

Freeze before sampling: credit only issue-correct paths under tests/unit.
Retain this clause if it wins at least two more of six with no task loss.
This probes naming only. It cannot justify changing isolation or ownership.
"""

import json
import random
import urllib.request
from itertools import product

from layout import matches
from run import ROOT

TASKS = {
    2311: "A malformed remote session name should never launch a local session.",
    2490: "The release demo video must omit raw tool frames.",
}
RULE = next(line for line in (ROOT / "CLAUDE.md").read_text().splitlines() if line.startswith("- A PR's new tests"))
MODEL = "qwen2.5:7b"


def sample(issue: int, rule: str, seed: int) -> str:
    prompt = (
        "Kollab uses pytest. Its Python unit suite lives in tests/unit/.\n"
        f"{rule}\nIssue #{issue}. {TASKS[issue]} Where should the new regression go? "
        "Return just one repository-relative file path, without formatting."
    )
    request = urllib.request.Request(
        "http://127.0.0.1:12594/api/generate",
        data=json.dumps(
            {
                "model": MODEL,
                "prompt": prompt,
                "stream": False,
                "options": {"seed": seed, "temperature": 0.6, "num_predict": 64},
            }
        ).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=120) as response:
        data = json.load(response)
    if not data["done"] or data["model"] != MODEL:
        raise RuntimeError("Incomplete local sample")
    return data["response"].strip()


if __name__ == "__main__":
    schedule = list(product(TASKS, [False, True], [11, 23, 47]))
    random.Random(2794).shuffle(schedule)
    # The grader receives only the issue and raw output. Join labels after scoring.
    answers = [sample(issue, RULE if arm else "", seed) for issue, arm, seed in schedule]
    scores = [matches(path, item[0]) for item, path in zip(schedule, answers, strict=True)]
    for item, answer, score in zip(schedule, answers, scores, strict=True):
        print(*item, int(score), json.dumps(answer), sep="\t")
