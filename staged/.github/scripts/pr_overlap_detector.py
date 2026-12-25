"""Flag open pull requests that appear to duplicate or overlap one another."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from typing import Any, Iterable

_ISSUE_REF = re.compile(
    r"\b(?:fix(?:es|ed)?|close[sd]?|resolve[sd]?|refs?)\s+#(\d+)\b", re.IGNORECASE
)
_GH_TIMEOUT_SECONDS = 30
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


def _sync_summary(repo: str, number: int, matches: list[OverlapMatch]) -> None:
    comments = _gh_pages(f"repos/{repo}/issues/{number}/comments?per_page=100")
    owned = [
        comment
        for comment in comments
        if (comment.get("user") or {}).get("login") == "github-actions[bot]"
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
    for pull in pulls:
        pr_number = int(pull["number"])
        pull["files"] = _gh_pages(f"repos/{repo}/pulls/{pr_number}/files?per_page=100")
    # Resolve merge bases only for pairs with potentially intersecting edits.
    needs_base: set[int] = set()
    for index, pull in enumerate(pulls):
        for other in pulls[:index]:
            if _shared_changed_files(pull, other):
                needs_base.update((int(pull["number"]), int(other["number"])))
    for pull in pulls:
        if int(pull["number"]) not in needs_base:
            continue
        base_sha = (pull.get("base") or {}).get("sha")
        head_sha = (pull.get("head") or {}).get("sha")
        if base_sha and head_sha:
            comparison = _gh_api(
                f"repos/{repo}/compare/{base_sha}...{head_sha}?per_page=1"
            )
            pull["_merge_base"] = (comparison.get("merge_base_commit") or {}).get("sha")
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
    for pr_number, matches in summaries.items():
        _sync_summary(repo, pr_number, matches)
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
