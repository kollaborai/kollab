from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_windows_desktop_release_smokes_agent_shell_through_staged_runtime():
    workflow = (ROOT / ".github/workflows/binaries.yml").read_text(encoding="utf-8")
    windows_job = workflow.split("  desktop-windows:", 1)[1].split(
        "\n  release-manifest:", 1
    )[0]

    stage = windows_job.index("stage --platform windows-x86_64")
    smoke = windows_job.index("scripts/desktop_agent_shell_smoke.py")

    assert stage < smoke
    assert "--no-sandbox" in windows_job[smoke:]
