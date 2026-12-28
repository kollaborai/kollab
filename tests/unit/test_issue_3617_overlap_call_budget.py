"""The overlap check stays cheap with many open pull requests (#3617)."""

from __future__ import annotations

import difflib
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "pr_overlap_detector_3617",
    Path(__file__).resolve().parents[2] / ".github/scripts/pr_overlap_detector.py",
)
assert SPEC and SPEC.loader
detector = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(detector)

REPO = "owner/repo"
BOT = "github-actions[bot]"
REAL_RUN = subprocess.run


MAIN = {
    "shared.py": "".join(f"line {n}\n" for n in range(40)),
    "old name.py": "".join(f"row {n}\n" for n in range(40)),
}


class FakeGitHub:
    """A repository on disk, and a `gh` that counts how often it is asked."""

    def __init__(self, folder: Path):
        self.folder, self.calls, self.writes = folder, [], []
        self.pulls: list[dict] = []
        self.comments: dict[int, list[dict]] = {}
        self.changes: dict[int, dict[str, str | None]] = {}

    def pull(self, number: int, changes: dict[str, str | None]) -> None:
        """Open a pull request; a file with no text is one that it removes."""
        self.changes[number], self.comments[number] = changes, []
        self.pulls.append(
            {
                "number": number,
                "state": "open",
                "title": "",
                "body": "",
                "head": {"ref": f"work/{number}", "sha": f"head{number}"},
                "base": {"ref": "main", "sha": "base"},
            }
        )

    def publish(self) -> None:
        """Write main and every pull request into the repository in one go."""
        stream: list[str] = []

        def commit(ref: str, files: dict[str, str | None], start: str = "") -> None:
            stream.append(
                f"commit {ref}\nmark :{len(stream) + 1}\n"
                f"committer t <t@example.invalid> 0 +0000\ndata 0\n{start}"
            )
            for name, text in files.items():
                stream[-1] += (
                    f"D {name}\n"
                    if text is None
                    else f"M 100644 inline {name}\ndata {len(text)}\n{text}\n"
                )

        commit("refs/heads/main", dict(MAIN))
        for number, changes in self.changes.items():
            commit(f"refs/pull/{number}/head", changes, "from :1\n")
        for argv, text in (
            (["init", "-q", "--bare", "-b", "main"], None),
            (["config", "uploadpack.allowFilter", "true"], None),
            (["config", "uploadpack.allowAnySHA1InWant", "true"], None),
            (["fast-import", "--quiet"], "".join(stream)),
        ):
            REAL_RUN(
                ["git", "-C", str(self.folder), *argv],
                input=text,
                text=True,
                check=True,
            )

    def files(self, number: int) -> list[dict]:
        found = []
        for name, text in self.changes[number].items():
            old, new = MAIN.get(name, "").split("\n"), (text or "").split("\n")
            rows = list(difflib.unified_diff(old, new, lineterm=""))[2:]
            found.append({"filename": name, "patch": "\n".join(rows)})
        return found

    def graphql(self, request: dict) -> dict:
        ids = (request.get("variables") or {}).get("ids")
        if ids:
            found = {c["node"]: c for many in self.comments.values() for c in many}
            return {
                "nodes": [
                    {"databaseId": found[i]["id"], "body": found[i]["body"]}
                    for i in ids
                ]
            }
        nodes = [
            {
                "number": pull["number"],
                "comments": {
                    "pageInfo": {"hasNextPage": len(many) > 100},
                    "nodes": [
                        {
                            "id": c["node"],
                            "author": {
                                "login": c["user"]["login"].removesuffix("[bot]")
                            },
                        }
                        for c in many[:100]
                    ],
                },
            }
            for pull in self.pulls
            for many in [self.comments[pull["number"]]]
        ]
        page = {"hasNextPage": False, "endCursor": None}
        return {"repository": {"pullRequests": {"pageInfo": page, "nodes": nodes}}}

    def answer(self, path: str, method: str, body: str | None):
        if path == "graphql":
            return {"data": self.graphql(json.loads(body or "{}"))}
        if method != "GET":
            text = json.loads(body or "{}")["body"]
            self.writes.append((method, path, text))
            return {}
        if "/pulls?" in path:
            return self.pulls
        if "/files?" in path:
            return self.files(int(path.split("/pulls/")[1].split("/")[0]))
        if "/comments?" in path:
            return self.comments[int(path.split("/issues/")[1].split("/")[0])]
        if "/compare/" in path:
            return {"merge_base_commit": {"sha": "base"}}
        raise AssertionError(path)

    def run(self, argv, **kwargs):
        if argv[0] != "gh":
            return REAL_RUN(argv, **kwargs)
        path = next(arg for arg in argv[2:] if not arg.startswith("--"))
        method = argv[argv.index("--method") + 1] if "--method" in argv else "GET"
        self.calls.append(path)
        found = self.answer(path, method, kwargs.get("input"))
        if "--slurp" in argv:
            found = [found]
        return subprocess.CompletedProcess(argv, 0, json.dumps(found), "")


def edit(name: str, line: int, text: str) -> dict[str, str | None]:
    rows = MAIN[name].split("\n")
    rows[line] = text
    return {name: "\n".join(rows)}


def comment(number: int, body: str, author: str = BOT) -> dict:
    return {
        "id": number,
        "node": f"IC_{number}",
        "user": {"login": author},
        "body": body,
    }


@pytest.fixture
def hub(tmp_path, monkeypatch):
    folder = tmp_path / "origin"
    folder.mkdir()
    fake = FakeGitHub(folder)
    monkeypatch.setattr(detector.subprocess, "run", fake.run)
    monkeypatch.setattr(
        detector, "_repository_url", lambda _repo: folder.as_uri(), raising=False
    )
    return fake


def test_forty_open_pull_requests_need_few_calls(hub):
    for number in range(1, 39):
        hub.pull(number, {f"own_{number}.py": "new\n"})
    hub.pull(39, edit("shared.py", 20, "first"))
    hub.pull(40, edit("shared.py", 20, "second"))

    hub.publish()
    matches = detector.check_pull_request(REPO, 40)

    assert [match.number for match in matches] == [39]
    assert hub.writes == [
        (
            "POST",
            "repos/owner/repo/issues/40/comments",
            "<!-- kollab-pr-overlap-summary -->\n"
            "Koordinator: possible overlap with these open PRs.\n\n"
            "- #39 — both PRs change overlapping lines in `shared.py`\n\n"
            "Compare the linked work before consolidating or closing a PR.",
        )
    ]
    assert len(hub.calls) <= 15, f"{len(hub.calls)} calls for 40 pull requests"


def test_pull_requests_that_all_share_a_file_need_no_more_calls(hub):
    for number in range(1, 21):
        hub.pull(number, edit("shared.py", number * 2 - 1, f"change {number}"))

    hub.publish()
    detector.check_pull_request(REPO, 20)

    assert len(hub.calls) <= 15 + len(hub.writes), hub.calls


def test_a_renamed_file_with_a_space_still_overlaps_its_old_name(hub):
    hub.pull(1, edit("old name.py", 5, "edited"))
    hub.pull(
        2,
        {
            "old name.py": None,
            "new name.py": edit("old name.py", 5, "moved")["old name.py"],
        },
    )

    hub.publish()
    (match,) = detector.check_pull_request(REPO, 2)

    assert match.reasons == ["both PRs change overlapping lines in `old name.py`"]


def test_text_that_looks_like_a_patch_header_is_only_text(hub):
    hub.pull(1, edit("old name.py", 5, "edited"))
    text = "++ old name.py\n-- old name.py\n@@ -6 +6 @@"
    hub.pull(2, edit("shared.py", 20, text))

    hub.publish()
    assert detector.check_pull_request(REPO, 2) == []


def test_an_old_summary_is_cleared_after_the_other_pull_request_closed(hub):
    hub.pull(2, edit("shared.py", 20, "second"))
    old = detector._summary_comment([detector.OverlapMatch(1, ["old reason"])])
    hub.comments[2] = [comment(6, old, author="somebody"), comment(7, old)]

    hub.publish()
    detector.check_pull_request(REPO, 1)

    assert hub.writes == [
        (
            "PATCH",
            "repos/owner/repo/issues/comments/7",
            "<!-- kollab-pr-overlap-summary -->\n"
            "Koordinator: no current overlaps detected.",
        )
    ]


def test_a_summary_after_a_hundred_other_comments_is_still_found(hub):
    hub.pull(2, edit("shared.py", 20, "second"))
    old = detector._summary_comment([detector.OverlapMatch(1, ["old reason"])])
    hub.comments[2] = [comment(n, "talk", author="somebody") for n in range(100, 200)]
    hub.comments[2].append(comment(7, old))

    hub.publish()
    detector.check_pull_request(REPO, 1)

    assert [write[1] for write in hub.writes] == ["repos/owner/repo/issues/comments/7"]
