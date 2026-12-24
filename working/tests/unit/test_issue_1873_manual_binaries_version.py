"""Manual Binaries runs derive macOS asset versions from the staged runtime (#1873)."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def test_macos_packaging_uses_runtime_version_when_dispatch_input_is_empty():
    workflow = yaml.safe_load((ROOT / ".github/workflows/binaries.yml").read_text())
    events = workflow.get("on", workflow.get(True))
    assert "version" not in (events.get("workflow_dispatch") or {}).get("inputs", {})

    desktop = workflow["jobs"]["desktop"]
    package = next(
        step for step in desktop["steps"]
        if step.get("name") == "Package unsigned desktop assets"
    )
    script = package["run"]

    assert 'shown="$("$APP/Contents/Resources/kollab" --version)"' in script
    assert 'VERSION="${VERSION:-${shown##* }}"' in script
    assert 'printf \'VERSION=%s\\n\' "$VERSION" >> "$GITHUB_ENV"' in script
    assert 'test "${shown##* }" = "$VERSION"' in script
    assert 'base="kollab-desktop-${{ matrix.platform }}-${VERSION}"' in script

    verify = next(
        step for step in desktop["steps"]
        if step.get("name", "").startswith("Verify the dmg layout")
    )
    notarize = next(
        step for step in desktop["steps"]
        if step.get("name", "").startswith("Notarize and staple the dmg")
    )
    assert "VERSION" not in verify.get("env", {})
    assert "VERSION" not in notarize.get("env", {})
