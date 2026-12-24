"""iOS store builds set CFBundleVersion to the plain build number (#2845)."""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def _ios_steps() -> list[dict[str, str]]:
    # BaseLoader keeps every scalar a string, like the #2154 workflow tests.
    workflow = yaml.load(
        (ROOT / ".github/workflows/mobile.yml").read_text(encoding="utf-8"),
        Loader=yaml.BaseLoader,
    )
    job = next(j for j in workflow["jobs"].values() if j.get("name") == "iOS archive")
    return job["steps"]


def test_ios_builds_set_the_bundle_version_instead_of_appending_a_build_number():
    builds = [s for s in _ios_steps() if "cargo tauri ios build" in s.get("run", "")]
    assert len(builds) == 2
    for step in builds:
        # --build-number appends to the app version: 0.32.0.29921487 has four parts.
        assert "--build-number" not in step["run"]
        assert '\\"bundleVersion\\":\\"$KOLLAB_BUILD_NUMBER\\"' in step["run"]


def test_ipa_check_requires_the_bundle_version_to_be_the_build_number():
    collect = next(
        s for s in _ios_steps() if s.get("name") == "Collect iOS IPA and verify release version"
    )
    assert 'app_info.get("CFBundleVersion")' in collect["run"]
    assert 'os.environ["KOLLAB_BUILD_NUMBER"]' in collect["run"]
