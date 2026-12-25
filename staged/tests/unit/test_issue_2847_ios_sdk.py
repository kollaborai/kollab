"""iOS store builds use an SDK App Store Connect accepts (#2847)."""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def _ios_job() -> dict[str, object]:
    workflow = yaml.load(
        (ROOT / ".github/workflows/mobile.yml").read_text(encoding="utf-8"),
        Loader=yaml.BaseLoader,
    )
    return next(j for j in workflow["jobs"].values() if j.get("name") == "iOS archive")


def test_ios_job_runs_on_an_image_with_xcode_26_or_later():
    # macos-15 defaults to Xcode 16.4 (iOS 18.5 SDK), which uploads refuse.
    runner = _ios_job()["runs-on"]
    assert runner.startswith("macos-")
    assert int(runner.removeprefix("macos-")) >= 26


def test_ipa_check_rejects_an_sdk_older_than_ios_26():
    collect = next(
        s
        for s in _ios_job()["steps"]
        if s.get("name") == "Collect iOS IPA and verify release version"
    )
    assert 'app_info.get("DTPlatformVersion"' in collect["run"]
    assert "< 26" in collect["run"]


def test_ios_build_cache_is_keyed_to_the_runner_image():
    # A target dir cached on another image keeps that image's Xcode paths and fails to link.
    job = _ios_job()
    cache = next(s for s in job["steps"] if s.get("uses", "").startswith("actions/cache@"))
    image = job["runs-on"]
    assert f"-{image}-" in cache["with"]["key"]
    restore_keys = [line for line in cache["with"]["restore-keys"].splitlines() if line.strip()]
    assert restore_keys and all(f"-{image}-" in line for line in restore_keys)
