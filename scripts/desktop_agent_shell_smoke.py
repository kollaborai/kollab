#!/usr/bin/env python3
"""Run basic agent shell commands through the staged desktop runtime."""

from __future__ import annotations

import argparse
import os
import subprocess
import tempfile
from pathlib import Path

SMOKE = r'''
import asyncio
import os
from pathlib import Path
from kollabor_agent.shell_executor import ShellExecutor

async def main():
    work = Path.cwd()
    echo = await ShellExecutor(agent_sandbox=True).run("echo hi", cwd=work, timeout=20)
    assert echo.success, f"sandboxed echo failed: {echo.error} {echo.stderr}"
    assert echo.stdout.strip() == "hi", f"unexpected echo output: {echo.stdout!r}"
    status = await ShellExecutor(agent_sandbox=True).run("git status --short", cwd=work, timeout=20)
    assert status.success, f"sandboxed git status failed: {status.error} {status.stderr}"
    print("sandboxed echo hi: passed")
    print("sandboxed git status: passed")

asyncio.run(main())
'''


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path)
    parser.add_argument(
        "--no-sandbox",
        action="store_true",
        help="run the shell commands without the OS sandbox",
    )
    args = parser.parse_args()
    runtime = args.runtime.resolve()
    assert runtime.is_file() and os.access(runtime, os.X_OK), f"runtime is not executable: {runtime}"

    with tempfile.TemporaryDirectory(prefix="kollab-agent-shell-smoke-") as scratch:
        root = Path(scratch)
        home, work = root / "home", root / "work"
        home.mkdir()
        work.mkdir()
        subprocess.run(["git", "init", "--quiet"], cwd=work, check=True)
        env = {
            **os.environ,
            "HOME": str(home),
            "SHELL": "/bin/zsh" if Path("/bin/zsh").exists() else "/bin/bash",
            "PEX_INTERPRETER": "1",
        }
        mode = "unsandboxed" if args.no_sandbox else "sandboxed"
        smoke = SMOKE.replace("agent_sandbox=True", f"agent_sandbox={not args.no_sandbox}")
        smoke = smoke.replace("sandboxed ", f"{mode} ")
        result = subprocess.run(
            [str(runtime), "-c", smoke],
            cwd=work,
            env=env,
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )
        print(result.stdout, end="")
        if result.returncode:
            raise SystemExit(
                f"packaged runtime agent shell smoke failed ({result.returncode}):\n"
                f"{result.stderr[-4000:]}"
            )
        expected = {f"{mode} echo hi: passed", f"{mode} git status: passed"}
        missing = expected.difference(result.stdout.splitlines())
        if missing:
            raise SystemExit(
                "packaged runtime did not execute the agent shell smoke; missing output: "
                + ", ".join(sorted(missing))
            )


if __name__ == "__main__":
    main()
