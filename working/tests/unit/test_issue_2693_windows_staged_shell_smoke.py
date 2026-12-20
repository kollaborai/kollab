"""Windows packaging must exercise staged agent shell commands."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_windows_packaging_runs_staged_agent_shell_smoke_without_sandbox():
    workflow = (ROOT / ".github/workflows/binaries.yml").read_text(encoding="utf-8")
    windows_job = workflow.split("  desktop-windows:", 1)[1].split("\n  release-manifest:", 1)[0]

    assert "scripts/desktop_agent_shell_smoke.py" in windows_job
    assert "--no-sandbox" in windows_job
