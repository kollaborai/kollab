"""Pick optional CI lanes from changed paths.
Webui skips only for explicitly safe paths; voice runs for voice or shared paths or empty input.
"""

import sys

VOICE_PREFIX = "packages/kollabor-voice/"
SHARED_FILES = {".github/workflows/ci.yml", "uv.lock", "pyproject.toml"}
SHARED_PREFIXES = (".github/actions/",)
WEBUI_SAFE_PREFIXES = (
    "changes/",
    "tests/unit/",
    "tests/tmux/specs/",
    ".github/ISSUE_TEMPLATE/",
)


def webui_path_is_safe(path: str) -> bool:
    """Return whether a changed path cannot affect the webui lane."""
    if path.startswith("tests/unit/") and "webui" in path.casefold():
        return False
    return path.startswith(WEBUI_SAFE_PREFIXES) or (
        "/" not in path and path.endswith(".md")
    )


# The stack starts the engine, the web UI and one real kollab session, so any of the app's code can break it.
UI_STACK_PREFIXES = ("kollabor/", "packages/", "plugins/", "scripts/readme_shots/")
UI_STACK_FILES = SHARED_FILES | {
    "kollabor_cli_main.py",
    "scripts/ci_changed_lanes.py",
    "tests/integration/test_issue_3160_ui_stack_e2e.py",
    "tests/unit/test_issue_3200_ui_stack_files.py",
}


def ui_stack_needed(paths: list[str]) -> bool:
    """Return whether the throwaway UI review stack must be checked for these changed paths (#3160)."""
    if not paths:
        return True
    return any(p in UI_STACK_FILES or p.startswith(UI_STACK_PREFIXES) for p in paths)


# The Mac sandbox check runs the agent shell on the project's one Mac, which also builds releases, so
# only a change to something the check depends on asks for it. The Linux sandbox job runs on every change.
# tests/unit/test_issue_3294_mac_sandbox_lane.py fails when an install or test setup file is missing here.
MAC_SANDBOX_PREFIXES = (
    "packages/kollabor-agent/",
    "packages/kollabor-config/",
    *SHARED_PREFIXES,
)
MAC_SANDBOX_FILES = SHARED_FILES | {
    "MANIFEST.in",
    "setup.py",
    "scripts/ci_changed_lanes.py",
    # The test setup and the modules it loads.
    "tests/conftest.py",
    "tests/process_scan_guard.py",
    "tests/unit/conftest.py",
    "tests/unit/test_relay_agent_bridge.py",
    "packages/kollabor-ai/src/kollabor_ai/acp_options.py",
    "plugins/hub/halt_runtime.py",
    "plugins/hub/presence.py",
    "plugins/hub/relay_client.py",
    # The tests the job runs.
    "tests/unit/test_issue_1037_agent_shell_os_sandbox.py",
    "tests/unit/test_issue_1915_agent_shell_zsh_macos.py",
    "tests/unit/test_issue_1920_platform_sandbox_gates.py",
}
# Each workspace package's own install files.
MAC_SANDBOX_NAMES = ("/pyproject.toml", "/hatch_build.py")


def mac_sandbox_needed(paths: list[str]) -> bool:
    """Return whether the macOS agent shell sandbox must be checked for these changed paths (#3294)."""
    if not paths:
        return True
    return any(
        p in MAC_SANDBOX_FILES
        or p.startswith(MAC_SANDBOX_PREFIXES)
        or p.endswith(MAC_SANDBOX_NAMES)
        for p in paths
    )


def lanes_for(paths: list[str]) -> dict[str, bool]:
    """Return which lanes must run for these changed paths."""
    if not paths:
        return {"webui": True, "voice": True}
    shared = any(p in SHARED_FILES or p.startswith(SHARED_PREFIXES) for p in paths)
    return {
        "webui": not all(webui_path_is_safe(p) for p in paths),
        "voice": shared or any(p.startswith(VOICE_PREFIX) for p in paths),
    }


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if "--all" in args:
        paths = []
    else:
        paths = [line.strip() for line in sys.stdin if line.strip()]
    lanes = lanes_for(paths)
    for name in ("webui", "voice"):
        print(f"{name}={str(lanes[name]).lower()}")
    print(f"ui_stack={str(ui_stack_needed(paths)).lower()}")
    print(f"mac_sandbox={str(mac_sandbox_needed(paths)).lower()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
