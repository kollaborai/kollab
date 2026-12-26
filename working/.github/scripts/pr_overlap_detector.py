"""Flag open pull requests that appear to duplicate or overlap one another."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from typing import Any, Iterable

_ISSUE_REF = re.compile(
    r"\b(?:fix(?:es|ed)?|close[sd]?|resolve[sd]?|refs?)\s+#(\d+)\b", re.IGNORECASE
)
_GH_TIMEOUT_SECONDS = 30
_GIT_TIMEOUT_SECONDS = 240
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+\d+(?:,\d+)? @@")
_GENERATED_FILES = frozenset(
    {
        "uv.lock",
        "poetry.lock",
        "package-lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "webui-workflow-inventory.json",
    }
)
_SUMMARY_MARKER = "<!-- kollab-pr-overlap-summary -->"
_LEGACY_MARKER = re.compile(r"<!-- kollab-pr-overlap:(\d+):(\d+) -->")
_BOT = "github-actions"
_COMMENTS_QUERY = """
query($owner: String!, $name: String!, $after: String) {
  repository(owner: $owner, name: $name) {
    pullRequests(states: OPEN, first: 50, after: $after) {
      pageInfo { hasNextPage endCursor }
      nodes {
        number
        comments(first: 100) {
          pageInfo { hasNextPage }
          nodes { id author { login } }
        }
      }
    }
  }
}
"""
_BODIES_QUERY = """
query($ids: [ID!]!) {
  nodes(ids: $ids) { ... on IssueComment { databaseId body } }
}
"""


class OverlapMatch:
    """One open PR that overlaps the event PR, with human-readable reasons."""

    __slots__ = ("number", "reasons")

    def __init__(self, number: int, reasons: list[str]):
        self.number = number
        self.reasons = reasons


def linked_issues(pull: dict[str, Any]) -> set[int]:
    text = "\n".join(str(pull.get(key) or "") for key in ("title", "body"))
    return {int(match) for match in _ISSUE_REF.findall(text)}


def _files(pull: dict[str, Any]) -> dict[str, str | None]:
    files: dict[str, str | None] = {}
    for item in pull.get("files", []):
        filename = item.get("filename")
        if not filename:
            continue
        patch = item.get("patch")
        files[str(filename)] = patch
        previous_filename = item.get("previous_filename")
        if previous_filename:
            files[str(previous_filename)] = patch
    return files


def _same_branch(left: dict[str, Any], right: dict[str, Any]) -> bool:
    if not left.get("ref") or left.get("ref") != right.get("ref"):
        return False
    left_repo = (left.get("repo") or {}).get("full_name")
    right_repo = (right.get("repo") or {}).get("full_name")
    if left_repo or right_repo:
        if left_repo and right_repo:
            return left_repo == right_repo
        left_label, right_label = left.get("label"), right.get("label")
        return bool(left_label and right_label and left_label == right_label)
    left_label, right_label = left.get("label"), right.get("label")
    return left_label == right_label if left_label and right_label else True


def _branch_reason(current: dict[str, Any], candidate: dict[str, Any]) -> str | None:
    current_head = current.get("head", {})
    current_base = current.get("base", {})
    candidate_head = candidate.get("head", {})
    candidate_base = candidate.get("base", {})
    if _same_branch(current_head, candidate_head):
        head_ref = current_head["ref"]
        return f"both PRs use head branch `{head_ref}`"
    if _same_branch(current_head, candidate_base):
        return f"PR #{candidate.get('number')} is stacked on branch `{current_head['ref']}`"
    if _same_branch(candidate_head, current_base):
        return f"PR #{current.get('number')} is stacked on branch `{candidate_head['ref']}`"
    return None


def _changed_lines(patch: str | None) -> tuple[set[int], set[int]]:
    """Return deleted base lines and insertion positions from a GitHub patch."""
    deleted: set[int] = set()
    inserted: set[int] = set()
    line: int | None = None
    insertion_start: int | None = None
    has_deletion = False

    def finish_edit() -> None:
        nonlocal insertion_start, has_deletion
        if insertion_start is not None and not has_deletion:
            inserted.add(insertion_start)
        insertion_start = None
        has_deletion = False

    for row in (patch or "").splitlines():
        hunk = _HUNK.match(row)
        if hunk:
            finish_edit()
            line = int(hunk.group(1)) + (hunk.group(2) == "0")
        elif line is not None and row.startswith("-"):
            has_deletion = True
            deleted.add(line)
            line += 1
        elif line is not None and row.startswith("+"):
            if insertion_start is None:
                insertion_start = line
        elif line is not None and row.startswith(" "):
            finish_edit()
            line += 1
    finish_edit()
    return deleted, inserted


def _line_overlap(left: str | None, right: str | None) -> bool:
    left_deleted, left_inserted = _changed_lines(left)
    right_deleted, right_inserted = _changed_lines(right)
    return bool(
        left_deleted & right_deleted
        or left_inserted & right_inserted
        or left_inserted & right_deleted
        or right_inserted & left_deleted
    )


def _shared_changed_files(
    current: dict[str, Any], candidate: dict[str, Any]
) -> list[str]:
    current_files = _files(current)
    candidate_files = _files(candidate)
    return sorted(
        name
        for name in current_files.keys() & candidate_files.keys()
        if name.rsplit("/", 1)[-1] not in _GENERATED_FILES
        and _line_overlap(current_files[name], candidate_files[name])
    )


def _file_overlap_reason(
    current: dict[str, Any], candidate: dict[str, Any]
) -> str | None:
    # GitHub's PR patches use the merge base, which can differ from base.sha.
    current_base = current.get("_merge_base")
    candidate_base = candidate.get("_merge_base")
    if not current_base or current_base != candidate_base:
        return None
    shared = _shared_changed_files(current, candidate)
    if len(shared) == 1:
        return f"both PRs change overlapping lines in `{shared[0]}`"
    if shared:
        return f"both PRs change overlapping lines in {len(shared)} files"
    return None


def find_overlaps(
    current: dict[str, Any], candidates: Iterable[dict[str, Any]]
) -> list[OverlapMatch]:
    current_number = int(current["number"])
    current_issues = linked_issues(current)
    matches: list[OverlapMatch] = []
    for candidate in candidates:
        if int(candidate.get("number", -1)) == current_number:
            continue
        if any(
            str((pull.get("head") or {}).get("ref") or "").startswith("merge-flow/")
            for pull in (current, candidate)
        ):
            continue
        if candidate.get("state", "open").lower() != "open":
            continue
        reasons = []
        for issue in sorted(current_issues & linked_issues(candidate)):
            reasons.append(f"both PRs link issue #{issue}")
        branch_reason = _branch_reason(current, candidate)
        if branch_reason:
            reasons.append(branch_reason)
        file_reason = _file_overlap_reason(current, candidate)
        if file_reason:
            reasons.append(file_reason)
        if reasons:
            matches.append(OverlapMatch(int(candidate["number"]), reasons))
    return matches


def _gh_api(path: str, *, method: str = "GET", body: str | None = None) -> Any:
    argv = ["gh", "api", path]
    if method != "GET":
        argv.extend(["--method", method])
    if body is not None:
        argv.extend(["--input", "-"])
    try:
        proc = subprocess.run(
            argv,
            input=body,
            capture_output=True,
            text=True,
            timeout=_GH_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"GitHub API request failed: {exc}") from exc
    if proc.returncode:
        raise RuntimeError(
            proc.stderr.strip() or f"GitHub API exited {proc.returncode}"
        )
    try:
        return json.loads(proc.stdout) if proc.stdout.strip() else None
    except json.JSONDecodeError as exc:
        raise RuntimeError("GitHub API returned invalid JSON") from exc


def _gh_pages(path: str) -> list[dict[str, Any]]:
    argv = ["gh", "api", "--paginate", "--slurp", path]
    try:
        proc = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=_GH_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"GitHub API request failed: {exc}") from exc
    if proc.returncode:
        raise RuntimeError(
            proc.stderr.strip() or f"GitHub API exited {proc.returncode}"
        )
    try:
        pages = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("GitHub API returned invalid paginated JSON") from exc
    return [item for page in pages for item in page]


def _graphql(query: str, variables: dict[str, Any]) -> dict[str, Any]:
    body = json.dumps({"query": query, "variables": variables})
    return _gh_api("graphql", method="POST", body=body)["data"]


def _bot_comments(repo: str) -> dict[int, list[dict[str, Any]]]:
    """This bot's comments on every open PR, in the shape of the REST API.

    A PR with more than 100 comments is left out, so its comments are read alone.
    """
    owner, name = repo.split("/", 1)
    owners: dict[str, int] = {}
    found: dict[int, list[dict[str, Any]]] = {}
    after = None
    while True:
        variables = {"owner": owner, "name": name, "after": after}
        page = _graphql(_COMMENTS_QUERY, variables)["repository"]["pullRequests"]
        for pull in page["nodes"]:
            if pull["comments"]["pageInfo"]["hasNextPage"]:
                continue
            found[int(pull["number"])] = []
            for comment in pull["comments"]["nodes"]:
                if (comment.get("author") or {}).get("login") == _BOT:
                    owners[comment["id"]] = int(pull["number"])
        if not page["pageInfo"]["hasNextPage"]:
            break
        after = page["pageInfo"]["endCursor"]
    # The texts of all comments together are too large for the first query.
    ids = list(owners)
    for start in range(0, len(ids), 100):
        part = ids[start : start + 100]
        for node_id, node in zip(part, _graphql(_BODIES_QUERY, {"ids": part})["nodes"]):
            if node:  # deleted since the first query
                found[owners[node_id]].append(
                    {
                        "id": node["databaseId"],
                        "user": {"login": f"{_BOT}[bot]"},
                        "body": node["body"],
                    }
                )
    return found


def _repository_url(repo: str) -> str:
    return f"https://github.com/{repo}"


def _git(folder: str, *args: str, stdin: str | None = None) -> str:
    # maintenance.auto: no clean-up in the background, the folder is removed right
    # afterwards. fetch.negotiationAlgorithm: do not tell the server which commits
    # are here. It would leave out their files, and those were never fetched.
    config = (
        "-c",
        "core.quotePath=false",
        "-c",
        "maintenance.auto=false",
        "-c",
        "fetch.negotiationAlgorithm=noop",
    )
    try:
        proc = subprocess.run(
            ["git", "-C", folder, *config, *args],
            input=stdin,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_GIT_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"git {args[0]} failed: {exc}") from exc
    if proc.returncode:
        raise RuntimeError(
            f"git {args[0]} failed: {proc.stderr.strip() or proc.returncode}"
        )
    return proc.stdout


def _parse_diff(text: str) -> list[dict[str, Any]]:
    """Turn the output of ``git diff --no-prefix`` into the files of the REST API."""
    files: list[dict[str, Any]] = []
    rows: list[str] = []
    in_hunks = False
    for line in text.split("\n"):
        if line.startswith("diff --git "):
            rows, in_hunks = [], False
            files.append({"filename": None, "patch": rows})
        elif not files:
            continue
        elif in_hunks or line.startswith("@@ "):
            in_hunks = True
            rows.append(line)
        elif line.startswith("rename from "):
            files[-1]["previous_filename"] = line.removeprefix("rename from ")
        elif line.startswith(("--- ", "+++ ")):
            # git ends a name that has a space in it with a tab
            name = line[4:].rstrip("\t")
            if name != "/dev/null":
                files[-1]["filename"] = name
    return [
        {**item, "patch": "\n".join(item["patch"])}
        for item in files
        if item["filename"]
    ]


def _load_changes(repo: str, pulls: list[dict[str, Any]]) -> None:
    """Add the merge base and the changed lines to each PR.

    They come from git, because git does not count against the API quota that all
    workflows of the repository share. The PRs' files are only read, never run.
    """
    if len(pulls) < 2:
        return
    bases = sorted({str(pull["base"]["ref"]) for pull in pulls})
    fetch = ("fetch", "--quiet", "--no-tags", "--filter=blob:none", "origin")
    with tempfile.TemporaryDirectory(prefix="pr-overlap-") as folder:
        _git(folder, "init", "--quiet", "--bare")
        _git(folder, "remote", "add", "origin", _repository_url(repo))
        _git(
            folder,
            *fetch,
            *(f"+refs/heads/{ref}:refs/heads/{ref}" for ref in bases),
            *(f"+refs/pull/{p['number']}/head:refs/pull/{p['number']}" for p in pulls),
        )
        blobs: set[str] = set()
        for pull in pulls:
            head = f"refs/pull/{pull['number']}"
            base = f"refs/heads/{pull['base']['ref']}"
            pull["_merge_base"] = _git(folder, "merge-base", base, head).strip()
            raw = _git(
                folder, "diff-tree", "-r", "--no-renames", pull["_merge_base"], head
            )
            for row in raw.splitlines():
                old_mode, new_mode, old, new = row.lstrip(":").split()[:4]
                blobs.update(
                    blob
                    for mode, blob in ((old_mode, old), (new_mode, new))
                    if mode not in ("000000", "160000")  # absent, submodule
                )
        # In one go; otherwise git asks for the contents of each PR on its own.
        if blobs:
            _git(folder, *fetch, "--stdin", stdin="\n".join(sorted(blobs)))
        for pull in pulls:
            pull["files"] = _parse_diff(
                _git(
                    folder,
                    "diff",
                    "--no-color",
                    "--no-ext-diff",
                    "--no-textconv",
                    "--no-prefix",
                    "--find-renames",
                    pull["_merge_base"],
                    f"refs/pull/{pull['number']}",
                )
            )


def _summary_comment(matches: list[OverlapMatch]) -> str:
    lines = [_SUMMARY_MARKER, "Koordinator: possible overlap with these open PRs.", ""]
    for match in sorted(matches, key=lambda item: item.number):
        lines.append(f"- #{match.number} — {', '.join(match.reasons)}")
    if matches:
        lines.extend(
            ["", "Compare the linked work before consolidating or closing a PR."]
        )
    else:
        lines = [_SUMMARY_MARKER, "Koordinator: no current overlaps detected."]
    return "\n".join(lines)


def _sync_summary(
    repo: str,
    number: int,
    matches: list[OverlapMatch],
    comments: list[dict[str, Any]] | None = None,
) -> None:
    if comments is None:
        comments = _gh_pages(f"repos/{repo}/issues/{number}/comments?per_page=100")
    owned = [
        comment
        for comment in comments
        if (comment.get("user") or {}).get("login") == f"{_BOT}[bot]"
    ]
    existing = next(
        (
            comment
            for comment in owned
            if _SUMMARY_MARKER in (comment.get("body") or "")
        ),
        None,
    )
    if not existing:
        # Previous versions already notified both PRs. Avoid a second notification
        # for those pairs when introducing the summary.
        legacy = {
            int(match.group(1))
            for comment in owned
            for match in _LEGACY_MARKER.finditer(comment.get("body") or "")
            if int(match.group(2)) == number
        }
        if not any(match.number not in legacy for match in matches):
            return
    body = _summary_comment(matches)
    if existing:
        if existing.get("body") != body:
            _gh_api(
                f"repos/{repo}/issues/comments/{int(existing['id'])}",
                method="PATCH",
                body=json.dumps({"body": body}),
            )
    else:
        _gh_api(
            f"repos/{repo}/issues/{number}/comments",
            method="POST",
            body=json.dumps({"body": body}),
        )


def check_pull_request(repo: str, number: int) -> list[OverlapMatch]:
    # Reconcile the complete open set so coalesced events and closures also
    # refresh existing summaries. Only the newer PR owns a summary.
    pulls = _gh_pages(f"repos/{repo}/pulls?state=open&per_page=100")
    pulls = sorted(
        (
            pull
            for pull in pulls
            if not str((pull.get("head") or {}).get("ref") or "").startswith(
                "merge-flow/"
            )
        ),
        key=lambda pull: int(pull["number"]),
    )
    _load_changes(repo, pulls)
    summaries: dict[int, list[OverlapMatch]] = {
        int(pull["number"]): [] for pull in pulls
    }
    event_matches: list[OverlapMatch] = []
    for index, newer in enumerate(pulls):
        newer_number = int(newer["number"])
        for older in pulls[:index]:
            older_number = int(older["number"])
            matches = find_overlaps(newer, [older])
            if not matches:
                continue
            reasons = matches[0].reasons
            summaries[newer_number].append(OverlapMatch(older_number, reasons))
            if number == newer_number:
                event_matches.append(OverlapMatch(older_number, reasons))
            elif number == older_number:
                event_matches.append(OverlapMatch(newer_number, reasons))
    comments = _bot_comments(repo)
    for pr_number, matches in summaries.items():
        _sync_summary(repo, pr_number, matches, comments.get(pr_number))
    return event_matches


def main() -> int:
    repo = os.environ.get("GH_REPO", "")
    number_text = os.environ.get("PR_NUMBER", "")
    if not re.fullmatch(r"[^/\s]+/[^/\s]+", repo) or not number_text.isdigit():
        print("GH_REPO and numeric PR_NUMBER are required", file=sys.stderr)
        return 2
    try:
        matches = check_pull_request(repo, int(number_text))
    except RuntimeError as exc:
        print(
            f"PR overlap check failed: {exc}. Check the GitHub API response and rerun the workflow.",
            file=sys.stderr,
        )
        return 1
    if matches:
        print(f"Found {len(matches)} open PR overlap(s) for #{number_text}.")
        for match in matches:
            print(
                f"#{number_text} overlaps #{match.number}: {', '.join(match.reasons)}"
            )
    else:
        print(f"No open PR overlap found for #{number_text}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
