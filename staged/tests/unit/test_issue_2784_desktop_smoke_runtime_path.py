"""The desktop release smoke steps must run the staged, executable runtime (#2784)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _smoke_commands() -> list[str]:
    workflow = (ROOT / ".github/workflows/binaries.yml").read_text(encoding="utf-8")
    return re.findall(r"run: python scripts/desktop_agent_shell_smoke\.py (.+)", workflow)


def test_macos_smoke_runs_the_runtime_python_inside_the_runtime_folder():
    # KOLLAB_APP_RUNTIME is a folder. Its kollab launcher only runs
    # `-m kollabor_cli_main` and rejects the smoke's `-c`, so the smoke runs the
    # app's own Python, which also needs no executable-bit fix.
    assert '"$KOLLAB_APP_RUNTIME/runtime/bin/python3.14"' in _smoke_commands()


def test_linux_smoke_runs_the_staged_copy_not_the_downloaded_artifact():
    # A downloaded workflow artifact loses its executable bit; `stage` writes the
    # executable copy under desktop/src-tauri/binaries.
    commands = _smoke_commands()
    assert "dist/bin/kollab-linux-x86_64" not in commands
    assert "desktop/src-tauri/binaries/kollab-x86_64-unknown-linux-gnu" in commands
