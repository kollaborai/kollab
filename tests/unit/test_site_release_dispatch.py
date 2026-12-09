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
    script = next(step['run'] for step in job()['steps'] if step['name'] == 'Notify the site of the published source')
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
    config, app, notify = task['steps']
    assert config['id'] == 'site-app-config'
    assert app['id'] == 'site-app'
    assert app['continue-on-error'] is True
    assert app['with']['owner'] == 'kollaborai'
    assert app['with']['repositories'] == 'kollabor.ai'
    assert app['with']['permission-contents'] == 'write'
    assert 'permission-pull-requests' not in app['with']
    assert notify['env'] == {'GH_TOKEN': '${{ steps.site-app.outputs.token }}',
                             'RELEASE_TAG': '${{ needs.validate.outputs.tag }}',
                             'SOURCE_SHA': '${{ needs.validate.outputs.source_sha }}'}
    jobs = yaml.safe_load((ROOT / '.github/workflows/publish.yml').read_text())['jobs']
    for name, other in jobs.items():
        if name != 'notify-site':
            assert 'SITE_RELEASE_APP_PRIVATE_KEY' not in str(other)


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
    assert 'unavailable' in result.stdout
    assert not payload.exists()
    result, summary, payload = run_notification(tmp_path, 'test-token', 1)
    assert result.returncode == 0
    assert 'dispatch failed' in summary.read_text()
    assert 'test-token' not in result.stdout + result.stderr


def test_configuration_preflight_does_not_expose_key_and_handles_missing_parts(tmp_path):
    config = job()['steps'][0]['run']
    for index, (client, key, expected) in enumerate([
        ('', '', 'false'), ('client', '', 'false'), ('', 'secret-key', 'false'),
        ('client', 'secret-key', 'true'),
    ]):
        output = tmp_path / f'output-{index}'
        env = os.environ | {'APP_CLIENT_ID': client, 'APP_PRIVATE_KEY': key,
                            'GITHUB_OUTPUT': str(output)}
        result = subprocess.run(['bash', '-c', config], env=env, text=True, capture_output=True)
        assert result.returncode == 0
        assert output.read_text().strip() == f'configured={expected}'
        assert 'secret-key' not in result.stdout + result.stderr
