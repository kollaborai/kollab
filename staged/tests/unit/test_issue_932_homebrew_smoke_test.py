"""Regression coverage for the local Homebrew smoke script."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SMOKE_SCRIPT = REPO_ROOT / "scripts" / "homebrew_smoke_test.sh"


@pytest.fixture
def smoke_environment(tmp_path: Path) -> dict[str, str]:
    state = tmp_path / "state"
    prefix = tmp_path / "prefix"
    (prefix / "bin").mkdir(parents=True)
    (prefix / "libexec" / "bin").mkdir(parents=True)
    state.mkdir()
    version_file = tmp_path / "version-output"
    version_file.write_text("kollab 1.0.1\n", encoding="utf-8")
    (prefix / "bin/kollab").write_text(
        "#!/usr/bin/env bash\n"
        'printf \'cli %s\\n\' "$*" >> "$BREW_CALL_LOG"\n'
        'cat "$BREW_VERSION_OUTPUT_FILE"\n',
        encoding="utf-8",
    )
    (prefix / "libexec/bin/python").write_text(
        '#!/usr/bin/env bash\nprintf \'python %s\\n\' "$*" >> "$BREW_CALL_LOG"\n'
        'exec "$REAL_PYTHON" "$@"\n',
        encoding="utf-8",
    )
    (prefix / "bin/kollab").chmod(0o755)
    (prefix / "libexec/bin/python").chmod(0o755)
    calls = tmp_path / "brew-calls"
    fake_brew = tmp_path / "brew"
    fake_brew.write_text(
        "#!/usr/bin/env bash\n"
        "set -eu\n"
        'printf \'%s\\n\' "$*" >> "$BREW_CALL_LOG"\n'
        'case "$1" in\n'
        '  list) test -f "$BREW_STATE/installed" && exit 0 || exit 1 ;;\n'
        '  install|reinstall)\n'
        '    if [[ "${BREW_FAIL_INSTALL:-}" == 1 ]]; then exit 17; fi\n'
        '    touch "$BREW_STATE/installed"\n'
        '    exit 0 ;;\n'
        '  test)\n'
        '    if [[ "${BREW_INTERRUPT_TEST:-}" == 1 ]]; then kill -TERM "$PPID"; exit 0; fi\n'
        '    [[ "${BREW_FAIL_TEST:-}" != 1 ]] ;;\n'
        '  --prefix) printf \'%s\\n\' "$BREW_FAKE_PREFIX" ;;\n'
        '  *) exit 2 ;;\n'
        'esac\n',
        encoding="utf-8",
    )
    fake_brew.chmod(0o755)

    config_package = tmp_path / "config-package" / "kollabor_config"
    config_package.mkdir(parents=True)
    (config_package / "__init__.py").write_text("", encoding="utf-8")
    (config_package / "config_utils.py").write_text(
        "from pathlib import Path\n"
        "def initialize_config():\n"
        "    root = Path.home() / '.kollab/agents/default'\n"
        "    (root / 'sections').mkdir(parents=True)\n"
        "    (root / 'system_prompt.md').write_text('prompt', encoding='utf-8')\n"
        "    (root / 'sections/00-header.md').write_text('header', encoding='utf-8')\n"
        "def initialize_system_prompt():\n"
        "    pass\n",
        encoding="utf-8",
    )

    return {
        **os.environ,
        "BREW_BIN": str(fake_brew),
        "BREW_CALL_LOG": str(calls),
        "BREW_STATE": str(state),
        "BREW_FAKE_PREFIX": str(prefix),
        "BREW_VERSION_OUTPUT_FILE": str(version_file),
        "REAL_PYTHON": sys.executable,
        "PYTHONPATH": str(tmp_path / "config-package"),
    }


def run_smoke(env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(SMOKE_SCRIPT), *args],
        cwd=REPO_ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def brew_calls(env: dict[str, str]) -> list[str]:
    return Path(env["BREW_CALL_LOG"]).read_text(encoding="utf-8").splitlines()


def test_existing_formula_is_tested_without_reinstall_and_prefix_version_fails(
    smoke_environment: dict[str, str]
) -> None:
    env = smoke_environment
    Path(env["BREW_STATE"], "installed").touch()
    Path(env["BREW_VERSION_OUTPUT_FILE"]).write_text("kollab 1.0.10\n", encoding="utf-8")
    result = run_smoke(env, "1.0.1")

    assert result.returncode != 0
    assert "expected version 1.0.1" in result.stderr
    assert brew_calls(env) == [
        "list --versions kollaborai/tap/kollab",
        "test kollaborai/tap/kollab",
        "--prefix kollab",
        "cli --version",
    ]


def test_missing_formula_does_not_install_without_explicit_flag(
    smoke_environment: dict[str, str],
) -> None:
    result = run_smoke(smoke_environment)

    assert result.returncode != 0
    assert "--install" in result.stderr
    assert brew_calls(smoke_environment) == ["list --versions kollaborai/tap/kollab"]


def test_explicit_first_install_checks_formula_cli_and_seeded_files(
    smoke_environment: dict[str, str],
) -> None:
    result = run_smoke(smoke_environment, "--install", "1.0.1")

    assert result.returncode == 0, result.stderr
    assert "Homebrew smoke test passed" in result.stdout
    assert "cli --version" in brew_calls(smoke_environment)
    assert "python -" in brew_calls(smoke_environment)
    assert brew_calls(smoke_environment)[1] == "install kollaborai/tap/kollab"
    assert "test kollaborai/tap/kollab" in brew_calls(smoke_environment)


def test_explicit_install_refuses_to_replace_existing_formula(
    smoke_environment: dict[str, str],
) -> None:
    Path(smoke_environment["BREW_STATE"], "installed").touch()
    result = run_smoke(smoke_environment, "--install")

    assert result.returncode != 0
    assert "already installed" in result.stderr
    assert all(not call.startswith(("install ", "reinstall ")) for call in brew_calls(smoke_environment))


def test_malformed_version_output_fails(smoke_environment: dict[str, str]) -> None:
    Path(smoke_environment["BREW_VERSION_OUTPUT_FILE"]).write_text(
        "kollab 1.0.1 extra\n", encoding="utf-8"
    )
    Path(smoke_environment["BREW_STATE"], "installed").touch()
    result = run_smoke(smoke_environment, "1.0.1")

    assert result.returncode != 0
    assert "invalid version output" in result.stderr


def test_extra_version_output_fails(smoke_environment: dict[str, str]) -> None:
    Path(smoke_environment["BREW_VERSION_OUTPUT_FILE"]).write_text(
        "kollab 1.0.1\nwarning: stale binary\n", encoding="utf-8"
    )
    Path(smoke_environment["BREW_STATE"], "installed").touch()
    result = run_smoke(smoke_environment, "1.0.1")

    assert result.returncode != 0
    assert "invalid version output" in result.stderr


@pytest.mark.parametrize("trailing_newlines", [2, 3])
def test_trailing_blank_version_lines_fail(
    smoke_environment: dict[str, str], trailing_newlines: int
) -> None:
    Path(smoke_environment["BREW_STATE"], "installed").touch()
    Path(smoke_environment["BREW_VERSION_OUTPUT_FILE"]).write_text(
        "kollab 1.0.1" + "\n" * trailing_newlines, encoding="utf-8"
    )

    result = run_smoke(smoke_environment, "1.0.1")

    assert result.returncode != 0
    assert "invalid version output" in result.stderr


def test_nul_version_output_fails(smoke_environment: dict[str, str]) -> None:
    Path(smoke_environment["BREW_STATE"], "installed").touch()
    Path(smoke_environment["BREW_VERSION_OUTPUT_FILE"]).write_bytes(b"kollab 1.0.1\0\n")

    result = run_smoke(smoke_environment, "1.0.1")

    assert result.returncode != 0
    assert "invalid version output" in result.stderr


def test_failed_formula_test_cleans_temporary_homebrew_user_state(
    smoke_environment: dict[str, str], tmp_path: Path
) -> None:
    Path(smoke_environment["BREW_STATE"], "installed").touch()
    env = {**smoke_environment, "BREW_FAIL_TEST": "1"}
    result = run_smoke(env)

    assert result.returncode != 0
    home_line = next(line for line in result.stdout.splitlines() if line.startswith("Home:"))
    assert not Path(home_line.removeprefix("Home:").strip()).exists()
    assert not list(tmp_path.glob("kollab-brew-cache.*"))


def test_interrupted_formula_test_cleans_temporary_homebrew_user_state(
    smoke_environment: dict[str, str],
) -> None:
    Path(smoke_environment["BREW_STATE"], "installed").touch()
    env = {**smoke_environment, "BREW_INTERRUPT_TEST": "1"}
    result = run_smoke(env)

    assert result.returncode == 143
    home_line = next(line for line in result.stdout.splitlines() if line.startswith("Home:"))
    assert not Path(home_line.removeprefix("Home:").strip()).exists()


@pytest.mark.parametrize("version", ["1.0.1-alpha..beta", "1.0.1+build..7", "1.0.1-01"])
def test_invalid_semver_identifiers_are_rejected(
    smoke_environment: dict[str, str], version: str
) -> None:
    Path(smoke_environment["BREW_STATE"], "installed").touch()
    Path(smoke_environment["BREW_VERSION_OUTPUT_FILE"]).write_text(
        f"kollab {version}\n", encoding="utf-8"
    )
    result = run_smoke(smoke_environment)

    assert result.returncode != 0
    assert "invalid version output" in result.stderr


def test_invalid_expected_semver_is_rejected(smoke_environment: dict[str, str]) -> None:
    result = run_smoke(smoke_environment, "1.0.1-alpha..beta")

    assert result.returncode != 0
    assert "expected version is malformed" in result.stderr
