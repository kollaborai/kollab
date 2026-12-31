"""Open and resolve priority issues for CI runs on the main branch."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from collections.abc import Callable, Sequence
from typing import Any

Gh = Callable[[Sequence[str]], str | dict[str, Any] | list[Any]]


def _run_gh(args: Sequence[str]) -> str:
    result = subprocess.run(
        ["gh", *args],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "gh api failed")
    return result.stdout


def _decode_payload(payload: str | dict[str, Any] | list[Any]) -> Any:
    if isinstance(payload, (dict, list)):
        return payload
    text = payload.strip()
    if not text:
        return []
    try:
        decoded = json.loads(text)
    except json.JSONDecodeError:
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    if isinstance(decoded, str):
        try:
            return json.loads(decoded)
        except json.JSONDecodeError:
            return decoded
    return decoded


def _api(
    gh: Gh,
    path: str,
    *,
    method: str = "GET",
    fields: dict[str, str | list[str]] | None = None,
    paginate: bool = False,
) -> Any:
    args = ["api", path]
    if paginate:
        args.extend(["--paginate", "--slurp"])
    if method != "GET":
        args.extend(["--method", method])
    for key, value in (fields or {}).items():
        values = value if isinstance(value, list) else [value]
        for item in values:
            field_name = f"{key}[]" if isinstance(value, list) else key
            args.extend(["-f", f"{field_name}={item}"])
    return _decode_payload(gh(args))


def _rows(payload: Any, key: str | None = None) -> list[dict[str, Any]]:
    if isinstance(payload, dict):
        if key is not None and key in payload:
            return _rows(payload[key])
        return [payload]
    if isinstance(payload, list):
        rows: list[dict[str, Any]] = []
        for item in payload:
            rows.extend(_rows(item, key))
        return rows
    return []


def _issue_body(
    sha: str,
    run_url: str,
    failed_jobs: list[str],
    pull: dict[str, Any] | None,
    *,
    runner_lost: bool = False,
) -> str:
    job_lines = [f"- {name}" for name in failed_jobs]
    if not job_lines:
        job_lines = ["- No failed job names were reported."]
    lines = [
        f"<!-- main-red:{sha} -->",
        "## Main branch CI failure",
        "",
        f"Workflow run: {run_url}",
        "",
        "Failed jobs:",
        *job_lines,
    ]
    if pull:
        lines.extend(
            [
                "",
                f"Pull request: [#{pull['number']}]({pull['html_url']})",
            ]
        )
    if runner_lost:
        lines.extend(["", "The runner lost communication with the server again after a retry."])
    else:
        lines.extend(["", "Try reverting the merge with:", "", f"`git revert -m 1 {sha}`"])
    return "\n".join(lines)


def open_main_red_issue(
    repo: str, run_id: str, *, gh: Gh = _run_gh, attempt: int | None = None
) -> dict[str, Any]:
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo, flags=re.ASCII):
        raise ValueError("repo must be in owner/repo form")
    if not re.fullmatch(r"[1-9][0-9]*", str(run_id)):
        raise ValueError("run id must be a positive integer")

    run = _api(gh, f"repos/{repo}/actions/runs/{run_id}")
    sha = run.get("head_sha")
    run_url = run.get("html_url")
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-fA-F]{40}", sha):
        raise ValueError("workflow run did not include a valid head SHA")
    if not isinstance(run_url, str) or not run_url:
        raise ValueError("workflow run did not include a URL")

    if attempt is not None and (run.get("run_attempt") != attempt or run.get("status") != "completed"):
        print("Run has moved on; skipping stale event.")
        return {}

    jobs_payload = _api(
        gh,
        f"repos/{repo}/actions/runs/{run_id}/jobs?per_page=100",
        paginate=True,
    )
    failed = [job for job in _rows(jobs_payload, "jobs") if job.get("conclusion") == "failure"]
    failed_jobs = [str(job["name"]) for job in failed if job.get("name")]
    actual_failures = [job for job in failed if job.get("name") != "ci/tests"]
    runner_lost = bool(actual_failures) and type(run.get("run_attempt")) is int and run["run_attempt"] > 0
    for job in actual_failures:
        steps = job.get("steps")
        job_id = job.get("id")
        if (not isinstance(steps, list) or any(
            not isinstance(step, dict) or step.get("conclusion") == "failure" for step in steps
        ) or not isinstance(job_id, int) or job_id <= 0):
            runner_lost = False
            break
    for job in actual_failures if runner_lost else []:
        annotations = _api(
            gh, f"repos/{repo}/check-runs/{job['id']}/annotations?per_page=100", paginate=True
        )
        if not any(
            "lost communication with the server" in str(row.get("message", "")).lower()
            for row in _rows(annotations)
        ):
            runner_lost = False
            break
    if runner_lost and run["run_attempt"] == 1:
        _api(gh, f"repos/{repo}/actions/runs/{run_id}/rerun-failed-jobs", method="POST")
        print("Requested a retry after runner communication was lost.")
        return {}

    pulls_payload = _api(
        gh,
        f"repos/{repo}/commits/{sha}/pulls?per_page=100",
        paginate=True,
    )
    pulls = _rows(pulls_payload, "pulls")
    pull = pulls[0] if pulls else None

    marker = f"<!-- main-red:{sha} -->"
    issues_payload = _api(
        gh,
        f"repos/{repo}/issues?state=all&per_page=100",
        paginate=True,
    )
    existing = [
        issue
        for issue in _rows(issues_payload, "issues")
        if "pull_request" not in issue and marker in str(issue.get("body", ""))
    ]
    if existing:
        keep = min(existing, key=lambda row: row["number"])
        body = _issue_body(sha, run_url, failed_jobs, pull, runner_lost=runner_lost)
        fields = {"body": body} if keep.get("body") != body else {}
        if keep.get("state") == "closed":
            fields["state"] = "open"
        if fields:
            _api(
                gh,
                f"repos/{repo}/issues/{keep['number']}",
                method="PATCH",
                fields=fields,
            )
            keep.update(fields)
        for duplicate in existing:
            if duplicate is not keep and duplicate.get("state") != "closed":
                _api(
                    gh,
                    f"repos/{repo}/issues/{duplicate['number']}",
                    method="PATCH",
                    fields={"state": "closed"},
                )
        print(f"main red issue already exists: {keep.get('html_url', keep.get('number'))}")
        _ensure_pr_comment(gh, repo, pull, keep)
        return keep

    title = f"main CI red at {sha[:7]}"
    if pull:
        title += f" after #{pull['number']}"
    body = _issue_body(sha, run_url, failed_jobs, pull, runner_lost=runner_lost)
    issue_payload = _api(
        gh,
        f"repos/{repo}/issues",
        method="POST",
        fields={
            "title": title,
            "body": body,
            "labels": ["bug", "priority/p0", "area/ci"],
        },
    )
    issue = issue_payload if isinstance(issue_payload, dict) else {}
    # A run that overlapped this one may have created an issue between the lookup and the
    # create. The lowest-numbered issue for the commit stays open; later ones close themselves.
    after = _api(gh, f"repos/{repo}/issues?state=all&per_page=100", paginate=True)
    earlier = [
        row
        for row in _rows(after, "issues")
        if "pull_request" not in row
        and marker in str(row.get("body", ""))
        and isinstance(row.get("number"), int)
        and isinstance(issue.get("number"), int)
        and row["number"] < issue["number"]
    ]
    if earlier:
        keep = min(earlier, key=lambda row: row["number"])
        _api(gh, f"repos/{repo}/issues/{issue['number']}", method="PATCH", fields={"state": "closed"})
        _ensure_pr_comment(gh, repo, pull, keep)
        print(f"closed duplicate main red issue: {keep.get('html_url', keep.get('number'))}")
        return keep
    _ensure_pr_comment(gh, repo, pull, issue)
    print(f"created main red issue: {issue.get('html_url', issue.get('number'))}")
    return issue


def _ensure_pr_comment(gh: Gh, repo: str, pull: dict[str, Any] | None, issue: dict[str, Any]) -> None:
    """Post the PR comment that links the issue, unless it is already there."""
    url = issue.get("html_url")
    if not pull or not isinstance(url, str):
        return
    comments = _api(gh, f"repos/{repo}/issues/{pull['number']}/comments?per_page=100", paginate=True)
    if any(url in str(row.get("body", "")) for row in _rows(comments)):
        return
    _api(
        gh,
        f"repos/{repo}/issues/{pull['number']}/comments",
        method="POST",
        fields={"body": f"Main CI failure tracked in {url}"},
    )


def close_main_red_issues(repo: str, run_id: str, *, gh: Gh = _run_gh) -> None:
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo, flags=re.ASCII):
        raise ValueError("repo must be in owner/repo form")
    if not re.fullmatch(r"[1-9][0-9]*", str(run_id)):
        raise ValueError("run id must be a positive integer")
    run = _api(gh, f"repos/{repo}/actions/runs/{run_id}")
    sha, url = run.get("head_sha"), run.get("html_url")
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-fA-F]{40}", sha):
        raise ValueError("workflow run did not include a valid head SHA")
    if not isinstance(url, str) or not url:
        raise ValueError("workflow run did not include a URL")
    if (run.get("status") != "completed" or run.get("conclusion") != "success"
            or run.get("head_branch") != "main" or run.get("event") not in ("push", "workflow_dispatch")):
        raise ValueError("workflow run is not a successful main CI run")

    issues = _api(gh, f"repos/{repo}/issues?state=open&per_page=100", paginate=True)
    for issue in _rows(issues, "issues"):
        if "pull_request" in issue:
            continue
        marker = re.search(r"<!-- main-red:([0-9a-fA-F]{40}) -->", str(issue.get("body") or ""))
        if not marker:
            continue
        red_sha = marker.group(1)
        if red_sha.lower() != sha.lower():
            comparison = _api(gh, f"repos/{repo}/compare/{red_sha}...{sha}")
            if comparison.get("status") != "ahead":
                continue
        number = issue["number"]
        _api(gh, f"repos/{repo}/issues/{number}/comments", method="POST",
             fields={"body": f"Main CI is green: {url}"})
        _api(gh, f"repos/{repo}/issues/{number}", method="PATCH", fields={"state": "closed"})


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--close", action="store_true")
    parser.add_argument("--attempt", type=int)
    args = parser.parse_args(argv)
    if args.close:
        close_main_red_issues(args.repo, args.run_id, gh=_run_gh)
    else:
        open_main_red_issue(args.repo, args.run_id, attempt=args.attempt)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
