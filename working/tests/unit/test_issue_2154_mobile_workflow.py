"""Contracts for the signed mobile release workflow."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from scripts.check_android_page_size import validate_load_alignments

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_PATH = ROOT / ".github/workflows/mobile.yml"
ACTION_SHA = re.compile(r"^[^@\s]+@[0-9a-f]{40}$")
SECRET_REFERENCE = re.compile(r"secrets\.([A-Z][A-Z0-9_]*)")

SECRET_GATES = {
    "IOS_DIST_CERTIFICATE": "IOS_SIGNING_AVAILABLE",
    "IOS_DIST_CERTIFICATE_PASSWORD": "IOS_SIGNING_AVAILABLE",
    "IOS_APPSTORE_PROFILE": "IOS_SIGNING_AVAILABLE",
    "APPLE_API_KEY": "APPLE_UPLOAD_AVAILABLE",
    "APPLE_API_ISSUER": "APPLE_UPLOAD_AVAILABLE",
    "APPLE_API_PRIVATE_KEY": "APPLE_UPLOAD_AVAILABLE",
    "ANDROID_UPLOAD_KEYSTORE": "ANDROID_SIGNING_AVAILABLE",
    "ANDROID_UPLOAD_KEYSTORE_PASSWORD": "ANDROID_SIGNING_AVAILABLE",
    "ANDROID_UPLOAD_KEY_ALIAS": "ANDROID_SIGNING_AVAILABLE",
    "ANDROID_UPLOAD_KEY_PASSWORD": "ANDROID_SIGNING_AVAILABLE",
    "PLAY_SERVICE_ACCOUNT_JSON": "PLAY_UPLOAD_AVAILABLE",
}


@pytest.fixture(scope="module")
def workflow() -> dict[str, object]:
    # BaseLoader preserves the GitHub trigger key "on" as a string.
    parsed = yaml.load(
        WORKFLOW_PATH.read_text(encoding="utf-8"), Loader=yaml.BaseLoader
    )
    assert isinstance(parsed, dict)
    return parsed


def _strings(value: object):
    if isinstance(value, dict):
        for key, nested in value.items():
            yield from _strings(key)
            yield from _strings(nested)
    elif isinstance(value, list):
        for nested in value:
            yield from _strings(nested)
    elif isinstance(value, str):
        yield value


def test_mobile_workflow_triggers_only_rehearsal_builds_for_phone_paths(workflow):
    triggers = workflow["on"]
    assert triggers["workflow_dispatch"]["inputs"]["upload"]["type"] == "boolean"
    assert triggers["workflow_dispatch"]["inputs"]["upload"]["default"] == "false"
    assert triggers["workflow_call"]["inputs"]["upload"]["type"] == "boolean"
    assert triggers["workflow_call"]["inputs"]["upload"]["default"] == "false"
    assert triggers["pull_request"]["paths"] == [
        "desktop/src-tauri/**",
        "desktop/mobile/**",
        "packages/kollabor-webui/frontend/src/phonelink/**",
        ".github/workflows/mobile.yml",
    ]


def test_every_action_uses_a_full_commit_sha(workflow):
    uses_values = []
    for job in workflow["jobs"].values():
        for step in job["steps"]:
            if "uses" in step:
                uses_values.append(step["uses"])
    assert uses_values
    assert all(ACTION_SHA.fullmatch(value) for value in uses_values)


def test_secret_values_are_only_used_in_presence_guarded_steps(workflow):
    expected_by_gate: dict[str, set[str]] = {}
    for secret, gate in SECRET_GATES.items():
        expected_by_gate.setdefault(gate, set()).add(secret)

    availability_values = {}
    for job in workflow["jobs"].values():
        availability = {
            name: expression
            for name, expression in job.get("env", {}).items()
            if SECRET_REFERENCE.search(expression)
        }
        for name, expression in availability.items():
            assert name in expected_by_gate
            availability_values[name] = expression
            for secret in SECRET_REFERENCE.findall(expression):
                assert f"secrets.{secret} != ''" in expression

        for step in job["steps"]:
            references = {
                secret
                for value in _strings(step)
                for secret in SECRET_REFERENCE.findall(value)
            }
            if not references:
                continue
            condition = step.get("if", "")
            assert "github.event_name != 'pull_request'" in condition
            for secret in references:
                gate = SECRET_GATES[secret]
                assert f"env.{gate} == 'true'" in condition

    assert set(availability_values) == set(expected_by_gate)
    for gate, expected_secrets in expected_by_gate.items():
        assert (
            set(SECRET_REFERENCE.findall(availability_values[gate])) == expected_secrets
        )


def test_store_upload_steps_are_guarded_from_pull_requests(workflow):
    for job in workflow["jobs"].values():
        for step in job["steps"]:
            is_store_upload = step.get("uses", "").startswith(
                "r0adkll/upload-google-play@"
            ) or "xcrun altool --upload-app" in step.get("run", "")
            if is_store_upload:
                condition = step.get("if", "")
                assert "github.event_name != 'pull_request'" in condition
                assert "inputs.upload == true" in condition


def test_store_build_numbers_share_one_clock_across_entry_points(workflow):
    # github.run_number counts per workflow: a direct dispatch and a publish.yml call
    # would hand out overlapping numbers, and the stores reject a repeated or lower one.
    text = WORKFLOW_PATH.read_text(encoding="utf-8")
    assert "run_number" not in text
    assert "GITHUB_RUN_NUMBER" not in text
    for name in ("ios", "android"):
        runs = [step.get("run", "") for step in workflow["jobs"][name]["steps"]]
        assert any("KOLLAB_BUILD_NUMBER=" in run and "GITHUB_ENV" in run for run in runs), name


def test_store_builds_of_one_platform_never_run_side_by_side(workflow):
    # Build numbers come from the clock in whole seconds: two runs that reach that step in the
    # same second would get the same number. One queue per platform keeps store builds apart.
    for name in ("ios", "android"):
        concurrency = workflow["jobs"][name].get("concurrency") or {}
        assert f"'mobile-store-{name}'" in str(concurrency.get("group", "")), name
        assert str(concurrency.get("cancel-in-progress")).lower() == "false", name


def test_page_size_checker_rejects_load_segments_below_16_kib():
    output = """\
  Type Offset VirtAddr PhysAddr FileSiz MemSiz Flg Align
  LOAD 0x000000 0x000000 0x000000 0x001000 0x001000 R E 0x4000
  LOAD 0x001000 0x001000 0x001000 0x001000 0x001000 RW 0x1000
"""
    with pytest.raises(ValueError, match="below 16384 bytes"):
        validate_load_alignments(output, "libexample.so")
    assert validate_load_alignments(
        output.replace("0x1000", "0x4000"), "libexample.so"
    ) == [16_384, 16_384]
    with pytest.raises(ValueError, match="no LOAD segments"):
        validate_load_alignments(
            "There are no program headers in this file.", "libempty.so"
        )
