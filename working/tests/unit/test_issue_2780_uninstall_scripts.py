"""uninstall.sh and uninstall.ps1 remove every Kollab install and keep data unless purged (#2780).

Each run gets a throwaway HOME and a PATH of logging stubs in front of /usr/bin:/bin,
so no package manager, keyring, service manager or process of the real machine is
touched. KOLLAB_UNINSTALL_ROOT moves /Applications and /etc into the sandbox.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import tomllib
from fnmatch import fnmatch
from pathlib import Path
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.skipif(
    sys.platform == "win32", reason="the stubs are shell scripts"
)

REPO_ROOT = Path(__file__).resolve().parents[2]
UNINSTALL_SH = REPO_ROOT / "uninstall.sh"
UNINSTALL_PS1 = REPO_ROOT / "uninstall.ps1"
DARWIN = sys.platform == "darwin"

# One stub for every external command the scripts call. It logs "<name> <args>"
# and answers the queries as if kollab were installed through uv and pipx.
STUB = r"""#!/bin/bash
name="$(basename "$0")"
echo "$name $*" >> "$STUB_LOG"
case "$name $*" in
    "uv tool list")
        printf 'kollab v0.31.0\n- kollab\n'
        # A long listing after the match: a reader that quits early (grep -q) breaks the pipe.
        # Written by this process, like uv itself, so it dies of SIGPIPE.
        if [[ -n "${STUB_UV_FILLER:-}" ]]; then
            for ((i = 0; i < 50000; i++)); do echo "- filler $i"; done
        fi ;;
    "pipx list --short") echo "kollab 0.31.0" ;;
    "systemctl disable --now "*) [[ -n "${STUB_SYSTEMCTL_FAIL_DISABLE:-}" ]] && exit 23 ;;
    "brew list --formula kollab") exit 1 ;;
    "python3 -m pip show kollab"|"python -m pip show kollab")
        [[ -n "${STUB_EDITABLE:-}" ]] || exit 1
        printf 'Name: kollab\nEditable project location: %s\n' "$STUB_EDITABLE" ;;
    "security find-generic-password -s kollab") exit 0 ;;
    "security "*) exit 44 ;;
    "secret-tool search --all service kollab") echo "[/1]" ;;
    "dpkg -S /usr/share/kollab/runtime/kollab") echo "kollab: /usr/share/kollab/runtime/kollab" ;;
    "pgrep "*) [[ -n "${STUB_PGREP_PIDS:-}" ]] && echo "$STUB_PGREP_PIDS"; exit 0 ;;
    "sudo "*) exec "$@" ;;
    "cmdkey /list")
        echo "    Target: LegacyGeneric:target=kollab"
        echo "    Target: LegacyGeneric:target=openai@kollab"
        echo "    Target: LegacyGeneric:target=git:https://github.com" ;;
esac
exit 0
"""
STUBBED = (
    "uv pipx brew python3 python security secret-tool launchctl systemctl sudo dpkg "
    "pgrep cmdkey"
).split()


class Sandbox:
    def __init__(self, root: Path):
        self.home = root / "home"
        self.system = root / "system"
        self.log = root / "stub.log"
        self.bin = root / "bin"
        for directory in (self.home, self.system, self.bin):
            directory.mkdir()
        self.log.touch()
        for name in STUBBED:
            stub = self.bin / name
            stub.write_text(STUB, encoding="utf-8")
            stub.chmod(0o755)
        self.env = {
            "HOME": str(self.home),
            "PATH": f"{self.bin}:/usr/bin:/bin",
            "STUB_LOG": str(self.log),
            "KOLLAB_UNINSTALL_ROOT": str(self.system),
            "LANG": "C",
        }

    def make(self, relative: str, content: str = "x", *, binary: bool = False) -> Path:
        path = self.home / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        if binary:
            path.write_bytes(b"\x7fELF" + b"\0" * 16)
            path.chmod(0o755)
        else:
            path.write_text(content, encoding="utf-8")
        return path

    def calls(self) -> str:
        return self.log.read_text(encoding="utf-8")


def info_plist(bundle_id: str, comment: str = "") -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
        '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
        '<plist version="1.0"><dict>'
        f"<key>CFBundleIdentifier</key><string>{bundle_id}</string>"
        f"<key>Comment</key><string>{comment}</string>"
        "</dict></plist>\n"
    )


@pytest.fixture
def box(tmp_path: Path) -> Sandbox:
    sandbox = Sandbox(tmp_path)
    sandbox.make(".local/bin/kollab", binary=True)
    sandbox.make(".local/share/kollab/venv/bin/python")
    sandbox.make(".kollab/config.json", "{}")
    sandbox.make(".kollab-dev/config.json", "{}")
    if DARWIN:
        sandbox.make("Library/Caches/ai.kollabor.kollab/cache.db")
    else:
        sandbox.make(".local/share/ai.kollabor.kollab/state.json")
    return sandbox


def run_sh(box: Sandbox, *args: str, **kwargs) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["/bin/bash", str(UNINSTALL_SH), *args],
        env={**box.env, **kwargs.pop("env", {})},
        text=True,
        capture_output=True,
        timeout=120,
        check=False,
        **kwargs,
    )


def test_dry_run_lists_every_install_and_changes_nothing(box: Sandbox) -> None:
    result = run_sh(box, "--dry-run")

    assert result.returncode == 0, result.stderr
    out = result.stdout
    assert f"release binary {box.home}/.local/bin/kollab" in out
    assert "uv tool install of kollab" in out
    assert "pipx install of kollab" in out
    assert f"kept {box.home}/.kollab (--purge deletes it)" in out
    assert "Dry run: nothing changed." in out
    assert (box.home / ".local/bin/kollab").exists()
    assert (box.home / ".local/share/kollab/venv").exists()
    assert "uninstall" not in box.calls()


def test_yes_removes_the_programs_and_keeps_the_data(box: Sandbox) -> None:
    result = run_sh(box, "--yes")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Kollab is uninstalled." in result.stdout
    assert not (box.home / ".local/bin/kollab").exists()
    assert not (box.home / ".local/share/kollab/venv").exists()
    assert "uv tool uninstall kollab" in box.calls()
    assert "pipx uninstall kollab" in box.calls()
    assert (box.home / ".kollab/config.json").exists()
    assert (box.home / ".kollab-dev/config.json").exists()
    assert "delete-generic-password" not in box.calls()
    assert "secret-tool clear" not in box.calls()


def test_purge_deletes_the_data_and_the_keyring_entries(box: Sandbox) -> None:
    result = run_sh(box, "--yes", "--purge")

    assert result.returncode == 0, result.stdout + result.stderr
    assert not (box.home / ".kollab").exists()
    assert not (box.home / ".kollab-dev").exists()
    if DARWIN:
        assert not (box.home / "Library/Caches/ai.kollabor.kollab").exists()
        assert "security delete-generic-password -s kollab" in box.calls()
    else:
        assert not (box.home / ".local/share/ai.kollabor.kollab").exists()
        assert "secret-tool clear service kollab" in box.calls()


def test_it_refuses_without_a_terminal_or_yes(box: Sandbox) -> None:
    result = run_sh(box, stdin=subprocess.DEVNULL, start_new_session=True)

    assert result.returncode == 1
    assert "Run it again with --yes" in result.stderr
    assert (box.home / ".local/bin/kollab").exists()
    assert "uninstall" not in box.calls()


def test_an_editable_source_checkout_is_left_alone(box: Sandbox) -> None:
    result = run_sh(box, "--yes", env={"STUB_EDITABLE": "/src/kollab"})

    assert result.returncode == 0, result.stdout + result.stderr
    assert "source checkout at /src/kollab" in result.stdout
    assert "pip uninstall" not in box.calls()


def test_a_long_tool_listing_still_finds_kollab(box: Sandbox) -> None:
    # Review run on a loaded host missed the uv install: grep -q quit early, uv
    # died of SIGPIPE and pipefail turned that into "not installed".
    result = run_sh(box, "--dry-run", env={"STUB_UV_FILLER": "1"})

    assert "uv tool install of kollab" in result.stdout


@pytest.mark.skipif(not DARWIN, reason="launchd is macOS")
def test_a_service_plist_is_a_service_not_data(box: Sandbox) -> None:
    box.make("Library/LaunchAgents/ai.kollabor.kollab-proj-1a2b3c4d.plist")

    out = run_sh(box, "--dry-run").stdout

    assert "kollab service ai.kollabor.kollab-proj-1a2b3c4d" in out
    assert "LaunchAgents/ai.kollabor.kollab-proj-1a2b3c4d.plist (--purge" not in out
    assert f"kept {box.home}/Library/Caches/ai.kollabor.kollab (--purge" in out


def test_a_pip_console_script_is_not_taken_for_the_binary(box: Sandbox) -> None:
    box.make(".local/bin/kollab", "#!/usr/bin/python3\nimport kollabor_cli_main\n")

    result = run_sh(box, "--dry-run")

    assert "release binary" not in result.stdout


def test_running_kollab_processes_are_stopped(box: Sandbox) -> None:
    # Orphan the process so init reaps it and `kill -0` stops seeing it.
    spawn = subprocess.run(
        ["/bin/sh", "-c", "sleep 300 >/dev/null 2>&1 & echo $!"],
        capture_output=True,
        text=True,
        check=True,
    )
    pid = int(spawn.stdout.strip())
    try:
        result = run_sh(box, "--yes", env={"STUB_PGREP_PIDS": str(pid)})

        assert result.returncode == 0, result.stdout + result.stderr
        assert f"stop process {pid}: sleep 300" in result.stdout
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            time.sleep(0.05)
        else:
            pytest.fail(f"process {pid} still running")
    finally:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


@pytest.mark.host_process_enumeration
def test_processes_match_on_the_program_not_a_mention(
    box: Sandbox, tmp_path: Path
) -> None:
    # The first draft matched any command line mentioning kollab: an agent whose
    # prompt named kollabor_cli_main, and the shell running the uninstaller.
    (box.bin / "pgrep").unlink()  # the real pgrep; --dry-run lists, never stops
    # A symlink to python, the way a venv links it: macOS kills a copied system
    # binary, and Ubuntu 26.04's multi-call sleep refuses another name. argv[0]
    # is all the match looks at.
    binary = tmp_path / "prog/kollab"
    binary.parent.mkdir()
    binary.symlink_to(sys.executable)
    script = tmp_path / "venv/bin/kollab"
    script.parent.mkdir(parents=True)
    script.write_text("import time\ntime.sleep(300)\n", encoding="utf-8")
    commands = {
        "binary": [str(binary), "-c", "import time; time.sleep(300)"],
        "console script": [sys.executable, str(script)],
        "shell mention": [
            "/bin/sh",
            "-c",
            "sleep 300; : -m kollabor_cli_main /x/kollab",
        ],
        "python mention": [
            sys.executable,
            "-c",
            "import time; time.sleep(300)  # -m kollabor_cli_main",
        ],
    }
    # Own sessions, so killing a group also ends the shell's sleep child.
    procs = {
        kind: subprocess.Popen(
            argv,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        for kind, argv in commands.items()
    }
    try:
        out = run_sh(box, "--dry-run").stdout
        dead = [kind for kind, proc in procs.items() if proc.poll() is not None]
    finally:
        for proc in procs.values():
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()

    assert not dead, f"decoys exited before the scan: {dead}"
    for kind in ("binary", "console script"):
        assert f"stop process {procs[kind].pid}:" in out, kind
    for kind in ("shell mention", "python mention"):
        assert f"stop process {procs[kind].pid}:" not in out, kind


@pytest.mark.skipif(not DARWIN, reason="launchd and Kollab.app are macOS")
def test_macos_service_and_app_are_removed(box: Sandbox) -> None:
    plist = box.make("Library/LaunchAgents/ai.kollabor.kollab-proj-1a2b3c4d.plist")
    app = box.system / "Applications/Kollab.app"
    (app / "Contents").mkdir(parents=True)
    (app / "Contents/Info.plist").write_text(info_plist("ai.kollabor.kollab"))
    other = box.home / "Applications/Kollab.app/Contents"
    other.mkdir(parents=True)
    (other / "Info.plist").write_text("<plist>com.example.other</plist>")

    result = run_sh(box, "--yes")

    assert result.returncode == 0, result.stdout + result.stderr
    assert not plist.exists()
    assert "launchctl bootout gui/" in box.calls()
    assert not app.exists()
    assert other.exists()
    assert "is not Kollab's" in result.stdout


@pytest.mark.skipif(not DARWIN, reason="Kollab.app is macOS")
def test_a_lookalike_app_naming_the_id_elsewhere_is_left_alone(box: Sandbox) -> None:
    # Review finding: the id anywhere in Info.plist was enough to delete the app.
    app = box.system / "Applications/Kollab.app"
    (app / "Contents").mkdir(parents=True)
    (app / "Contents/Info.plist").write_text(
        info_plist("com.example.lookalike", comment="not ai.kollabor.kollab")
    )

    result = run_sh(box, "--yes")

    assert app.exists()
    assert "is not Kollab's" in result.stdout


@pytest.mark.skipif(DARWIN, reason="systemd, .deb and AppImage are Linux")
def test_linux_service_package_and_appimage_are_removed(box: Sandbox) -> None:
    unit = box.system / "etc/systemd/system/kollab-proj-1a2b3c4d.service"
    unit.parent.mkdir(parents=True)
    unit.write_text("[Unit]\n", encoding="utf-8")
    image = box.make("Applications/Kollab_0.31.0_amd64.AppImage", binary=True)

    result = run_sh(box, "--yes")

    assert result.returncode == 0, result.stdout + result.stderr
    assert not unit.exists()
    assert "systemctl disable --now kollab-proj-1a2b3c4d.service" in box.calls()
    assert "dpkg -r kollab" in box.calls()
    assert not image.exists()


@pytest.mark.skipif(DARWIN, reason="systemd is Linux")
def test_systemd_stop_failure_is_reported(box: Sandbox) -> None:
    unit = box.system / "etc/systemd/system/kollab-proj.service"
    unit.parent.mkdir(parents=True)
    unit.write_text("[Unit]\n", encoding="utf-8")

    result = run_sh(box, "--yes", env={"STUB_SYSTEMCTL_FAIL_DISABLE": "1"})

    assert result.returncode == 1, result.stdout + result.stderr
    assert "Failed:" in result.stdout
    assert "kollab service kollab-proj.service" in result.stdout
    assert not unit.exists()


# --- uninstall.ps1 ---------------------------------------------------------

PWSH = shutil.which("pwsh")


def needs_pwsh(test):
    """pwsh present, and the guarded CI job: the process guard treats any script
    run by pwsh as opaque, and uninstall.ps1 does scan Win32_Process on Windows."""
    test = pytest.mark.host_process_enumeration(test)
    return pytest.mark.skipif(PWSH is None, reason="PowerShell 7 (pwsh) not installed")(
        test
    )


def run_ps1(box: Sandbox, *args: str) -> subprocess.CompletedProcess[str]:
    env = {
        **box.env,
        "USERPROFILE": str(box.home),
        "APPDATA": str(box.home / "AppData/Roaming"),
        "LOCALAPPDATA": str(box.home / "AppData/Local"),
    }
    return subprocess.run(
        [PWSH, "-NoProfile", "-NonInteractive", "-File", str(UNINSTALL_PS1), *args],
        env=env,
        text=True,
        capture_output=True,
        timeout=120,
        check=False,
    )


@needs_pwsh
def test_ps1_dry_run_lists_and_changes_nothing(box: Sandbox) -> None:
    result = run_ps1(box, "-DryRun")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "uv tool install of kollab" in result.stdout
    assert "pipx install of kollab" in result.stdout
    assert "kept 2 API key(s) in Credential Manager" in result.stdout
    assert (box.home / ".kollab").exists()
    assert "uninstall" not in box.calls()


@needs_pwsh
def test_ps1_purge_deletes_data_and_only_kollab_credentials(box: Sandbox) -> None:
    box.make("AppData/Roaming/ai.kollabor.kollab/state.json")
    box.make("AppData/Local/ai.kollabor.kollab/EBWebView/x")

    result = run_ps1(box, "-Yes", "-Purge")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Kollab is uninstalled." in result.stdout
    assert not (box.home / ".kollab").exists()
    assert not (box.home / ".kollab-dev").exists()
    assert not (box.home / "AppData/Roaming/ai.kollabor.kollab").exists()
    assert not (box.home / "AppData/Local/ai.kollabor.kollab").exists()
    calls = box.calls()
    assert "uv tool uninstall kollab" in calls
    assert "cmdkey /delete:kollab" in calls
    assert "cmdkey /delete:openai@kollab" in calls
    assert "github" not in calls.split("cmdkey /list", 1)[1]


# (image name, Win32_Process.CommandLine, is it Kollab)
PS1_PROCESSES = [
    ("kollab.exe", r"C:\Users\a\.local\bin\kollab.exe --detached", True),
    (
        "kollab-desktop.exe",
        r'"C:\Users\a\AppData\Local\Kollab\kollab-desktop.exe"',
        True,
    ),
    (
        "python.exe",
        r'"C:\Python314\python.exe" -I -B -u -m kollabor_cli_main --web-ui',
        True,
    ),
    (
        "python.exe",
        r'"C:\Python314\python.exe" -c "from kollabor_webui import main; main()"',
        True,
    ),
    (
        "python.exe",
        r'"C:\uv\tools\kollab\Scripts\python.exe" "C:\uv\tools\kollab\Scripts\kollab.exe" --detached',
        True,
    ),
    (
        "python.exe",
        r'python.exe -c "import time; time.sleep(9)  # -m kollabor_cli_main"',
        False,
    ),
    (
        "python.exe",
        r'"C:\Python314\python.exe" review.py --notes "C:\x\kollab --flag"',
        False,
    ),
    ("pwsh.exe", r'pwsh -c "python -m kollabor_cli_main"', False),
    ("codex.exe", r"codex exec read C:\dev\kollab\uninstall.ps1", False),
]


def _ps1_process_mismatches(table: list, tmp_path: Path) -> str:
    """Test-KollabProcess, lifted out of uninstall.ps1 by its AST, run on each row."""
    rows = "\n".join(
        ",@('{}', '{}', ${})".format(
            name, line.replace("'", "''"), "true" if want else "false"
        )
        for name, line, want in table
    )
    probe = tmp_path / "probe.ps1"
    probe.write_text(
        f"""
$ast = [System.Management.Automation.Language.Parser]::ParseFile('{UNINSTALL_PS1}', [ref]$null, [ref]$null)
$fnType = [System.Management.Automation.Language.FunctionDefinitionAst]
$fn = $ast.Find({{ param($n) $n -is $fnType -and $n.Name -eq 'Test-KollabProcess' }}, $true)
Invoke-Expression $fn.Extent.Text
$rows = @(
{rows}
)
foreach ($r in $rows) {{
    $got = [bool](Test-KollabProcess $r[0] $r[1])
    if ($got -ne $r[2]) {{ "MISMATCH want=$($r[2]) $($r[0]) $($r[1])" }}
}}
""",
        encoding="utf-8",
    )
    result = subprocess.run(
        [PWSH, "-NoProfile", "-NonInteractive", "-File", str(probe)],
        text=True,
        capture_output=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


@needs_pwsh
def test_ps1_processes_match_on_the_program_not_a_mention(tmp_path: Path) -> None:
    # A python whose arguments only mention kollab is not Kollab.
    out = _ps1_process_mismatches(PS1_PROCESSES, tmp_path)

    assert "MISMATCH" not in out, out


@needs_pwsh
def test_ps1_lookalike_program_names_are_not_kollab(tmp_path: Path) -> None:
    # Review finding: '^kollab' force-stopped any program whose name starts so.
    lookalikes = [
        ("kollaboration.exe", r"C:\Tools\kollaboration.exe", False),
        ("kollab-helper.exe", r"C:\Tools\kollab-helper.exe --watch", False),
        ("kollabor.exe", r"C:\Tools\kollabor.exe", False),
        ("KOLLAB.EXE", r"C:\Users\a\.local\bin\KOLLAB.EXE", True),
    ]

    out = _ps1_process_mismatches(lookalikes, tmp_path)

    assert "MISMATCH" not in out, out


@needs_pwsh
def test_ps1_refuses_without_a_console_or_yes(box: Sandbox) -> None:
    result = run_ps1(box)

    assert result.returncode == 1
    assert "Run it again with -Yes" in result.stdout
    assert (box.home / ".kollab").exists()
    assert "uninstall" not in box.calls()


# Drift guards: the uninstallers hardcode names that other files produce. Each
# test reads the producer, so renaming a service, folder, keyring entry, bundle id
# or package without updating uninstall.sh / uninstall.ps1 fails here.


def _found(pattern: str, path: Path) -> str:
    match = re.search(pattern, path.read_text(encoding="utf-8"))
    assert match, f"{pattern} not found in {path.name}"
    return match.group(1)


@pytest.mark.parametrize("dev", [False, True], ids=["stable", "dev"])
def test_uninstall_globs_match_the_service_names_kollab_writes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, dev: bool
) -> None:
    import kollabor_config.config_utils as config_utils
    from kollabor import service
    from plugins.hub import relay_selfhost

    monkeypatch.setattr(config_utils, "is_dev_runtime", lambda: dev)
    monkeypatch.setattr(relay_selfhost, "is_dev_runtime", lambda: dev)
    plist_glob = _found(r'LaunchAgents"/(\S+\.plist)', UNINSTALL_SH)
    unit_glob = _found(r'systemd/system"/(\S+\.service)', UNINSTALL_SH)

    monkeypatch.setattr(sys, "platform", "darwin")
    launchd = service._Manager(tmp_path / "My Project")
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(service, "has_systemd", lambda: True)
    systemd = service._Manager(tmp_path / "My Project")
    relay = relay_selfhost.unit_name(SimpleNamespace(domain="relay.example.com:8443"))

    assert fnmatch(service._plist_path(launchd.label).name, plist_glob)
    assert fnmatch(f"{systemd.label}.service", unit_glob)
    assert fnmatch(f"{relay}.service", unit_glob)
    assert f'"$ROOT{service.SYSTEMD_DIR}"' in UNINSTALL_SH.read_text(encoding="utf-8")


def test_uninstallers_name_the_folders_keys_and_app_kollab_uses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import kollabor_paths

    from kollabor_ai.providers import security

    sh = UNINSTALL_SH.read_text(encoding="utf-8")
    ps1 = UNINSTALL_PS1.read_text(encoding="utf-8")
    keyring = []
    for dev in (False, True):
        monkeypatch.setattr(security, "is_dev_runtime", lambda dev=dev: dev)
        keyring.append(security.APIKeyManager.service_name())
    tauri = json.loads(
        (REPO_ROOT / "desktop/src-tauri/tauri.conf.json").read_text(encoding="utf-8")
    )
    bin_default = _found(
        r'BIN_DIR="\$\{KOLLAB_INSTALL_DIR:-([^}]+)\}"', REPO_ROOT / "install.sh"
    )
    deb_runtime = _found(
        r'files = \{"([^"]+)"', REPO_ROOT / "scripts/desktop_release.py"
    )
    venv = _found(r"python3 -m venv ~/(\S+)", REPO_ROOT / "README.md")

    for name in (
        kollabor_paths.APP_CONFIG_DIR_NAME,
        kollabor_paths.DEV_CONFIG_DIR_NAME,
    ):
        assert name in sh and name in ps1, name
    for name in keyring:
        assert f"-s {name}" in sh or f"service {name}" in sh, name
    assert re.fullmatch(
        _found(r"-match '\^\(\.\+@\)\?(.+)\$'", UNINSTALL_PS1), keyring[0]
    )
    assert re.fullmatch(
        _found(r"-match '\^\(\.\+@\)\?(.+)\$'", UNINSTALL_PS1), keyring[1]
    )
    assert tauri["identifier"] in sh and tauri["identifier"] in ps1
    assert f"DisplayName -eq '{tauri['productName']}'" in ps1
    assert f"KOLLAB_INSTALL_DIR:-{bin_default}}}" in sh
    assert deb_runtime in sh
    assert venv in sh


def test_pip_patterns_cover_every_package_kollab_ships() -> None:
    dists = [
        tomllib.loads((REPO_ROOT / "pyproject.toml").read_text())["project"]["name"]
    ]
    for pyproject in sorted(REPO_ROOT.glob("packages/*/pyproject.toml")):
        dists.append(tomllib.loads(pyproject.read_text())["project"]["name"])
    patterns = {
        "uninstall.sh": _found(r"s/\^(\([^)]*\))==", UNINSTALL_SH),
        "uninstall.ps1": _found(r"-match '\^(\([^)]*\))=='", UNINSTALL_PS1),
    }

    for script, pattern in patterns.items():
        missed = [dist for dist in dists if not re.fullmatch(pattern, dist)]
        assert not missed, f"{script} would leave {missed} installed"


def test_process_matchers_and_appimage_glob_fit_how_kollab_runs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from kollabor import binary
    from scripts import desktop_release

    sh_pattern = re.compile(_found(r"PROCESS_PATTERN='([^']+)'", UNINSTALL_SH))
    ps1_name = _found(r"\$Name -match '([^']+)'", UNINSTALL_PS1)
    module_prefixes = {
        "uninstall.sh": _found(r"\|-m (kollabor_)\|", UNINSTALL_SH),
        "uninstall.ps1": _found(r"-m\\s\+(kollabor_)\|", UNINSTALL_PS1),
    }
    cmd_name = _found(r'(?m)^CMD_NAME="([^"]+)"', REPO_ROOT / "install.sh")
    project = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text())["project"]
    desktop = tomllib.loads((REPO_ROOT / "desktop/src-tauri/Cargo.toml").read_text())[
        "package"
    ]["name"]

    # kollab_argv() is how kollab starts itself again: from source, from the
    # release binary (SCIE plus a pex venv), and from Kollab.app's runtime.
    pex = tmp_path / "pex"
    pex.mkdir()
    (pex / "PEX-INFO").write_text("{}")
    app = tmp_path / "Kollab.app/Contents/Resources/app-runtime/runtime"
    app.mkdir(parents=True)
    (app / "KOLLAB-APP").write_text("")
    monkeypatch.delenv("SCIE", raising=False)
    restarts = [binary.kollab_argv()]
    monkeypatch.setenv("SCIE", f"{tmp_path}/.local/bin/{cmd_name}")
    monkeypatch.setattr(sys, "prefix", str(pex))
    restarts.append(binary.kollab_argv())
    monkeypatch.delenv("SCIE")
    monkeypatch.setattr(sys, "prefix", str(app))
    restarts.append(binary.kollab_argv())

    command_lines = [" ".join([*argv, "--detached"]) for argv in restarts]
    command_lines += [
        f"/venv/bin/python3.14 /venv/bin/{script} --detached"
        for script in project["scripts"]
    ]
    command_lines.append(f"/Applications/Kollab.app/Contents/MacOS/{desktop}")
    for line in command_lines:
        assert sh_pattern.search(line), f"uninstall.sh would not stop: {line}"
    assert f'"$BIN_DIR/{cmd_name}"' in UNINSTALL_SH.read_text(encoding="utf-8")

    for exe in (cmd_name, desktop):
        assert re.match(ps1_name, f"{exe}.exe"), f"uninstall.ps1 would not stop {exe}"
    for script, target in project["scripts"].items():
        module = target.split(":")[0]
        for name, prefix in module_prefixes.items():
            assert module.startswith(prefix), f"{name} misses -m {module}"

    appimage_globs = re.findall(r'"\$image"/(\S+\.AppImage)', UNINSTALL_SH.read_text())
    tauri = json.loads(
        (REPO_ROOT / "desktop/src-tauri/tauri.conf.json").read_text(encoding="utf-8")
    )
    names = [
        name
        for name in desktop_release.desktop_names("linux-x86_64", "1.2.3")
        if name.endswith(".AppImage")
    ]
    names.append(f"{tauri['productName']}_1.2.3_amd64.AppImage")  # a local build
    for name in names:
        assert any(fnmatch(name, glob) for glob in appimage_globs), (
            f"uninstall.sh would not find {name}"
        )
