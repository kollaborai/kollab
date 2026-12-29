"""Regression coverage for mobile runner allocation retries."""

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / ".github/scripts/mobile_retry.py"
spec = importlib.util.spec_from_file_location("mobile_retry", SCRIPT)
mobile_retry = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mobile_retry)


@pytest.fixture
def run():
    return {"run_attempt": 1, "head_sha": "abc", "event": "pull_request"}


@pytest.fixture
def jobs():
    return [
        {"name": "iOS archive", "conclusion": "cancelled", "runner_id": 0,
         "runner_name": "", "steps": []},
        {"name": "Android bundle", "conclusion": "success", "runner_id": 7,
         "runner_name": "hosted", "steps": [{"conclusion": "success"}]},
    ]


@pytest.fixture
def prs():
    return [{"state": "open", "head": {"sha": "abc"}}]


def test_retries_recorded_allocation_failure(run, jobs, prs):
    assert mobile_retry.should_retry(run, jobs, prs)


def test_never_retries_started_or_mixed_failures(run, jobs, prs):
    jobs[0].update(runner_id=7, runner_name="hosted")
    assert not mobile_retry.should_retry(run, jobs, prs)
    jobs[0].update(runner_id=0, runner_name="", steps=[{"conclusion": "failure"}])
    assert not mobile_retry.should_retry(run, jobs, prs)
    jobs[0]["steps"] = []
    jobs[1]["conclusion"] = "failure"
    assert not mobile_retry.should_retry(run, jobs, prs)


def test_attempt_and_pull_request_guards(run, jobs, prs):
    run["run_attempt"] = 3
    assert not mobile_retry.should_retry(run, jobs, prs)
    run["run_attempt"] = 1
    prs[0]["head"]["sha"] = "new"
    assert not mobile_retry.should_retry(run, jobs, prs)
    prs[0]["head"]["sha"] = "abc"
    prs[0]["state"] = "closed"
    assert not mobile_retry.should_retry(run, jobs, prs)
    assert not mobile_retry.should_retry(run, jobs, [])


def test_requires_an_ios_allocation_failure_and_complete_jobs(run, jobs, prs):
    assert not mobile_retry.should_retry(run, [], prs)
    jobs[0]["name"] = "another job"
    assert not mobile_retry.should_retry(run, jobs, prs)
    jobs[0]["name"] = "iOS archive"
    jobs[0]["conclusion"] = None
    assert not mobile_retry.should_retry(run, jobs, prs)
    jobs[0]["conclusion"] = "skipped"
    assert not mobile_retry.should_retry(run, jobs, prs)
    jobs[0].pop("steps")
    assert not mobile_retry.should_retry(run, jobs, prs)
