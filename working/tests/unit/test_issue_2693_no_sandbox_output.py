"""The staged runtime smoke reports the shell mode it actually uses."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    ("arguments", "label"),
    [((), "sandboxed"), (("--no-sandbox",), "unsandboxed")],
)
def test_smoke_reports_selected_sandbox_mode(tmp_path, arguments, label):
    runtime = tmp_path / "runtime"
    runtime.write_text(
        f"#!{sys.executable}\n"
        "import sys, types\n"
        "from types import SimpleNamespace\n"
        "package = types.ModuleType('kollabor_agent')\n"
        "package.__path__ = []\n"
        "module = types.ModuleType('kollabor_agent.shell_executor')\n"
        "class ShellExecutor:\n"
        "    def __init__(self, agent_sandbox): pass\n"
        "    async def run(self, command, **kwargs):\n"
        "        output = 'hi\\n' if command == 'echo hi' else ''\n"
        "        return SimpleNamespace(success=True, stdout=output, error=None, stderr='')\n"
        "module.ShellExecutor = ShellExecutor\n"
        "sys.modules['kollabor_agent'] = package\n"
        "sys.modules['kollabor_agent.shell_executor'] = module\n"
        "code = sys.argv[sys.argv.index('-c') + 1]\n"
        "exec(compile(code, '<smoke>', 'exec'), {'__name__': '__main__'})\n",
        encoding="utf-8",
    )
    runtime.chmod(0o755)

    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/desktop_agent_shell_smoke.py"), *arguments, str(runtime)],
        cwd=tmp_path,
        env={**os.environ, "HOME": str(tmp_path), "PEX_INTERPRETER": "1"},
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert f"{label} echo hi: passed" in result.stdout
    assert f"{label} git status: passed" in result.stdout
