"""The release notification carries validated identity without affecting publishing."""
import json
import os
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def job():
    return yaml.safe_load((ROOT / '.github/workflows/publish.yml').read_text())['jobs']['notify-site']


def run_notification(tmp_path, token, gh_exit):
    script = job()['steps'][0]['run']
    gh = tmp_path / 'gh'
    gh.write_text('#!/bin/sh\ncat > "$PAYLOAD_PATH"\nexit "$GH_EXIT"\n')
    gh.chmod(0o755)
    summary = tmp_path / 'summary'
    env = os.environ | {
        'PATH': str(tmp_path) + os.pathsep + os.environ['PATH'],
        'GH_TOKEN': token,
        'GH_EXIT': str(gh_exit),
        'PAYLOAD_PATH': str(tmp_path / 'payload.json'),
        'GITHUB_STEP_SUMMARY': str(summary),
        'RELEASE_TAG': 'v1.2.3',
        'SOURCE_SHA': 'a' * 40,
    }
    result = subprocess.run(['bash', '-c', script], env=env, text=True, capture_output=True)
    return result, summary, tmp_path / 'payload.json'


def test_notification_runs_only_after_publish_with_separate_credential():
    task = job()
    assert task['needs'] == ['validate', 'release']
    assert task['permissions'] == {'contents': 'read'}
    assert len(task['steps']) == 1
    env = task['steps'][0]['env']
    assert env == {'GH_TOKEN': '${{ secrets.SITE_RELEASE_DISPATCH_TOKEN }}',
                   'RELEASE_TAG': '${{ needs.validate.outputs.tag }}',
                   'SOURCE_SHA': '${{ needs.validate.outputs.source_sha }}'}
    jobs = yaml.safe_load((ROOT / '.github/workflows/publish.yml').read_text())['jobs']
    for name, other in jobs.items():
        if name != 'notify-site':
            assert 'SITE_RELEASE_DISPATCH_TOKEN' not in str(other)


def test_notification_sends_exact_identity(tmp_path):
    result, _, payload = run_notification(tmp_path, 'test-token', 0)
    assert result.returncode == 0, result.stderr
    assert json.loads(payload.read_text()) == {
        'event_type': 'kollab-release-published',
        'client_payload': {'tag': 'v1.2.3', 'source_sha': 'a' * 40},
    }
    assert 'test-token' not in result.stdout + result.stderr


def test_missing_or_failed_dispatch_warns_without_failing_publication(tmp_path):
    result, summary, payload = run_notification(tmp_path, '', 0)
    assert result.returncode == 0
    assert 'not configured' in result.stdout
    assert not payload.exists()
    result, summary, payload = run_notification(tmp_path, 'test-token', 1)
    assert result.returncode == 0
    assert 'dispatch failed' in summary.read_text()
    assert 'test-token' not in result.stdout + result.stderr
