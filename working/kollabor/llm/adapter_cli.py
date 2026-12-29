"""Let ACP adapters run the Claude Code or Codex CLI the person already has (#2705).

Installing an adapter also pulls a private copy of the CLI it drives. Both adapters
read an env var naming another CLI, so Kollab points it at the installed one when
that one is at least as new as the bundled copy: a session never runs an older CLI
than the adapter shipped with, and never an older one than the person uses.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from .node_runtime import _managed_dirs

# adapter command -> (env var it reads, CLI it drives, package with the bundled copy, its version field)
_ADAPTERS = {
    "claude-agent-acp": ("CLAUDE_CODE_EXECUTABLE", "claude", "@anthropic-ai/claude-agent-sdk", "claudeCodeVersion"),
    "codex-acp": ("CODEX_PATH", "codex", "@openai/codex", "version"),
}
_FIXED_DIRS = ("/opt/homebrew/bin", "/usr/local/bin")
_VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)")


def _version(text: str) -> tuple[int, ...] | None:
    match = _VERSION.search(text or "")
    return tuple(int(part) for part in match.groups()) if match else None


def _usable(path: str) -> bool:
    return bool(path) and os.path.isabs(path) and os.path.isfile(path) and os.access(path, os.X_OK)


def _bundled_version(adapter: str, package: str, field: str) -> str | None:
    """Version of the adapter's own copy: None when it has none, "" when unreadable."""
    starts = [Path(adapter).parent, *Path(os.path.realpath(adapter)).parents]
    for folder in starts:
        if "node_modules" not in folder.parts:
            continue
        for manifest in (folder / "node_modules" / package / "package.json", folder / package / "package.json"):
            if manifest.is_file():
                try:
                    return str(json.loads(manifest.read_text(encoding="utf-8")).get(field) or "")
                except (OSError, ValueError):
                    return ""
    return None


def _login_shell_which(name: str) -> str:
    """``command -v name`` in the login shell, whose PATH a Dock launch does not get."""
    shell = os.environ.get("SHELL") or "/bin/sh"
    try:
        result = subprocess.run(
            [shell, "-lc", f"command -v {name}"],
            check=False, capture_output=True, text=True, timeout=3, stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    lines = result.stdout.strip().splitlines()
    return lines[-1] if lines else ""


def _find_cli(name: str, search_path: str | None, home: Path, fixed_dirs: tuple[str, ...]) -> str:
    """The CLI on PATH, then the login shell's PATH, then where its installers put it."""
    found = (shutil.which(name) if search_path is None else shutil.which(name, path=search_path)) or ""
    if not _usable(found):
        found = _login_shell_which(name)
    candidates = [found, str(home / ".local/bin" / name), str(home / ".claude/local" / name)]
    candidates += [str(folder / name) for folder in _managed_dirs(home)]
    candidates += [str(Path(folder) / name) for folder in fixed_dirs]
    return next((candidate for candidate in candidates if _usable(candidate)), "")


def _cli_version(cli: str) -> tuple[int, ...] | None:
    try:
        result = subprocess.run([cli, "--version"], check=False, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return _version(result.stdout) if result.returncode == 0 else None


def installed_cli_env(
    adapter: str,
    search_path: str | None = None,
    home: Path | None = None,
    fixed_dirs: tuple[str, ...] = _FIXED_DIRS,
) -> dict[str, str]:
    """Env telling ``adapter`` to run the installed CLI, or {} to keep its bundled copy."""
    name = Path(adapter).name
    name = name.rsplit(".", 1)[0] if name.lower().endswith((".cmd", ".exe")) else name
    if name not in _ADAPTERS:
        return {}
    variable, cli_name, package, field = _ADAPTERS[name]
    cli = _find_cli(cli_name, search_path, home or Path.home(), fixed_dirs)
    installed = _cli_version(cli) if cli else None
    if installed is None:
        return {}
    bundled = _bundled_version(adapter, package, field)
    if bundled is None and (Path(adapter).parent.parent.parent / ".kollab-cli-required").is_file():
        return {}
    if bundled is not None:
        bundled_key = _version(bundled)
        if bundled_key is None or installed < bundled_key:
            return {}
    return {variable: cli}
