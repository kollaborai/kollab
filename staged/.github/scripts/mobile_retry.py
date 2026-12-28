"""Retry mobile runs only when runner allocation prevented the iOS job starting."""

import json
import os
import subprocess
import urllib.request


def should_retry(run, jobs, pull_requests):
    if not isinstance(run.get("run_attempt"), int) or not 1 <= run["run_attempt"] < 3:
        return False
    if run.get("event") == "pull_request" and (
        not pull_requests
        or any(pr.get("state") != "open" or pr.get("head", {}).get("sha") != run.get("head_sha")
               for pr in pull_requests)
    ):
        return False
    failed = [job for job in jobs if job.get("conclusion") not in ("success", "skipped")]
    return (
        any(job.get("name") == "iOS archive" and job.get("conclusion") == "cancelled" for job in failed)
        and all(
            job.get("conclusion") in ("failure", "cancelled", "timed_out")
            and job.get("runner_id") in (0, None)
            and job.get("runner_name") == ""
            and job.get("steps") == []
            for job in failed
        )
    )


def gh_api(endpoint, *args):
    output = subprocess.check_output(["gh", "api", endpoint, *args], text=True)
    return json.loads(output) if output else None


def public_api(endpoint):
    request = urllib.request.Request(
        f"https://api.github.com/{endpoint}",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "kollab-mobile-retry"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def main():
    repo = os.environ["GITHUB_REPOSITORY"]
    with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as event_file:
        event_run = json.load(event_file)["workflow_run"]
    run_id = event_run["id"]
    attempt = event_run["run_attempt"]
    base = f"repos/{repo}"
    run = gh_api(f"{base}/actions/runs/{run_id}")
    if run.get("status") != "completed" or run.get("run_attempt") != attempt:
        print("Run has already moved on; skipping retry.")
        return
    pages = gh_api(f"{base}/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100", "--paginate", "--slurp")
    jobs = [job for page in pages for job in page["jobs"]]
    prs = []
    if run.get("event") == "pull_request":
        # The public endpoint works without granting this workflow pull-requests access.
        prs = public_api(f"{base}/commits/{run['head_sha']}/pulls?per_page=100")
    if should_retry(run, jobs, prs):
        subprocess.run(["gh", "api", "--method", "POST", f"{base}/actions/runs/{run_id}/rerun-failed-jobs"], check=True)
        print("Requested a retry of jobs that never started.")
    else:
        print("Run is not eligible for a retry.")


if __name__ == "__main__":
    main()
