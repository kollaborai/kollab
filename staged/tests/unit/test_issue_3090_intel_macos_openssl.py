"""Regression tests for Intel macOS static OpenSSL and Mach-O portability (#3090)."""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
BUILD_BINARY_SCRIPT = ROOT / "scripts" / "build_binary.py"
BINARIES_WORKFLOW = ROOT / ".github" / "workflows" / "binaries.yml"

_spec = importlib.util.spec_from_file_location(
    "kollab_build_binary_3090", BUILD_BINARY_SCRIPT
)
assert _spec is not None and _spec.loader is not None
build_binary = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build_binary)

MACHO_64_LE = bytes.fromhex("cffaedfe") + b"\x00" * 12
MACHO_FAT_2 = bytes.fromhex("cafebabe00000002") + b"\x00" * 8
JAVA_CLASS_MAGIC = bytes.fromhex("cafebabe00000041") + b"\x00" * 8


def _fake_otool(responses: dict[tuple[str, str], subprocess.CompletedProcess[str]]):
    def runner(command: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        assert command[0] == "otool"
        flag, target = command[1], Path(command[2]).name
        key = (flag, target)
        if key not in responses:
            raise AssertionError(f"unexpected otool call: {command}")
        return responses[key]

    return runner


def _ok(stdout: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(["otool"], 0, stdout=stdout, stderr="")


def _lc_build_version(minos: str) -> str:
    return (
        "Load command 8\n"
        "      cmd LC_BUILD_VERSION\n"
        "  cmdsize 24\n"
        " platform 1\n"
        f"    minos {minos}\n"
        "      sdk 15.0\n"
    )


def _lc_version_min_macosx(version: str) -> str:
    return (
        "Load command 8\n"
        "      cmd LC_VERSION_MIN_MACOSX\n"
        "  cmdsize 16\n"
        f"  version {version}\n"
        "      sdk 11.0\n"
    )


def _lc_rpath(path: str) -> str:
    return (
        "Load command 12\n"
        "      cmd LC_RPATH\n"
        "  cmdsize 32\n"
        f"     path {path} (offset 12)\n"
    )


def test_macho_portability_rejects_homebrew_openssl_dependency(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    so = tmp_path / "site-packages/cryptography/hazmat/bindings/_rust.abi3.so"
    so.parent.mkdir(parents=True)
    so.write_bytes(MACHO_64_LE)

    responses = {
        ("-D", so.name): _ok(
            f"{so}:\n@rpath/cryptography.hazmat.bindings._rust.abi3.so\n"
        ),
        ("-L", so.name): _ok(
            f"{so}:\n"
            "\t@rpath/cryptography.hazmat.bindings._rust.abi3.so "
            "(compatibility version 0.0.0, current version 0.0.0)\n"
            "\t/usr/local/opt/openssl@3/lib/libssl.3.dylib "
            "(compatibility version 3.0.0, current version 3.0.0)\n"
            "\t/usr/local/opt/openssl@3/lib/libcrypto.3.dylib "
            "(compatibility version 3.0.0, current version 3.0.0)\n"
            "\t/usr/lib/libiconv.2.dylib "
            "(compatibility version 7.0.0, current version 7.0.0)\n"
            "\t/usr/lib/libSystem.B.dylib "
            "(compatibility version 1.0.0, current version 1351.0.0)\n"
        ),
        ("-l", so.name): _ok(_lc_build_version("10.12")),
    }
    monkeypatch.setattr(build_binary.subprocess, "run", _fake_otool(responses))

    with pytest.raises(ValueError) as exc_info:
        build_binary.check_macos_portability(tmp_path)

    message = str(exc_info.value)
    assert "/usr/local/opt/openssl@3/lib/libssl.3.dylib" in message
    assert "/usr/local/opt/openssl@3/lib/libcrypto.3.dylib" in message
    assert "@rpath/cryptography.hazmat.bindings._rust.abi3.so" not in message


def test_macho_portability_accepts_system_loader_path_and_universal_binaries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rust_so = tmp_path / "lib/_rust.abi3.so"
    helper = tmp_path / "lib/libhelper.dylib"
    sodium = tmp_path / "lib/_sodium.abi3.so"
    java_file = tmp_path / "lib/Fake.class"
    rust_so.parent.mkdir(parents=True)
    rust_so.write_bytes(MACHO_64_LE)
    helper.write_bytes(MACHO_64_LE)
    sodium.write_bytes(MACHO_FAT_2)
    java_file.write_bytes(JAVA_CLASS_MAGIC)

    responses = {
        ("-D", rust_so.name): _ok(
            f"{rust_so}:\n@rpath/cryptography.hazmat.bindings._rust.abi3.so\n"
        ),
        ("-L", rust_so.name): _ok(
            f"{rust_so}:\n"
            "\t@rpath/cryptography.hazmat.bindings._rust.abi3.so "
            "(compatibility version 0.0.0, current version 0.0.0)\n"
            "\t@loader_path/libhelper.dylib "
            "(compatibility version 1.0.0, current version 1.0.0)\n"
            "\t/usr/lib/libiconv.2.dylib "
            "(compatibility version 7.0.0, current version 7.0.0)\n"
            "\t/usr/lib/libSystem.B.dylib "
            "(compatibility version 1.0.0, current version 1351.0.0)\n"
        ),
        ("-l", rust_so.name): _ok(_lc_build_version("11.0")),
        ("-D", helper.name): _ok(f"{helper}:\n@loader_path/libhelper.dylib\n"),
        ("-L", helper.name): _ok(
            f"{helper}:\n"
            "\t@loader_path/libhelper.dylib "
            "(compatibility version 1.0.0, current version 1.0.0)\n"
            "\t/System/Library/Frameworks/Security.framework/Versions/A/Security "
            "(compatibility version 1.0.0, current version 60000.0.0)\n"
        ),
        ("-l", helper.name): _ok(_lc_version_min_macosx("10.15")),
        ("-D", sodium.name): _ok(
            f"{sodium} (architecture x86_64):\n"
            f"{sodium} (architecture arm64):\n"
        ),
        ("-L", sodium.name): _ok(
            f"{sodium} (architecture x86_64):\n"
            "\t/usr/lib/libSystem.B.dylib "
            "(compatibility version 1.0.0, current version 1351.0.0)\n"
            f"{sodium} (architecture arm64):\n"
            "\t/usr/lib/libSystem.B.dylib "
            "(compatibility version 1.0.0, current version 1351.0.0)\n"
        ),
        ("-l", sodium.name): _ok(
            _lc_build_version("10.15") + _lc_build_version("11.0")
        ),
    }
    monkeypatch.setattr(build_binary.subprocess, "run", _fake_otool(responses))

    checked = build_binary.check_macos_portability(tmp_path)
    assert checked == 3


@pytest.mark.parametrize(
    "bad_dep",
    [
        "@loader_path/missing.dylib",
        "@loader_path/../../escape.dylib",
        "@rpath/libexternal.dylib",
        "/opt/homebrew/opt/openssl@3/lib/libssl.3.dylib",
    ],
)
def test_macho_portability_rejects_nonportable_or_missing_relative_deps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad_dep: str
) -> None:
    bundle = tmp_path / "bundle"
    so = bundle / "pkg/ext.so"
    so.parent.mkdir(parents=True)
    so.write_bytes(MACHO_64_LE)
    (tmp_path / "escape.dylib").write_bytes(MACHO_64_LE)

    responses = {
        ("-D", so.name): _ok(f"{so}:\n@rpath/ext.so\n"),
        ("-L", so.name): _ok(
            f"{so}:\n"
            "\t@rpath/ext.so (compatibility version 0.0.0, current version 0.0.0)\n"
            f"\t{bad_dep} (compatibility version 1.0.0, current version 1.0.0)\n"
        ),
        ("-l", so.name): _ok(_lc_build_version("11.0")),
    }
    monkeypatch.setattr(build_binary.subprocess, "run", _fake_otool(responses))

    with pytest.raises(ValueError, match=re.escape(bad_dep)):
        build_binary.check_macos_portability(bundle)


def test_macho_portability_resolves_bundled_lc_rpath_and_rejects_external_rpath(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tk = tmp_path / "lib/python3.14/lib-dynload/_tkinter.cpython-314-darwin.so"
    tcl = tmp_path / "lib/libtcl9.0.dylib"
    tk.parent.mkdir(parents=True)
    tk.write_bytes(MACHO_64_LE)
    tcl.write_bytes(MACHO_64_LE)

    responses = {
        ("-D", tk.name): _ok(f"{tk}:\n"),
        ("-L", tk.name): _ok(
            f"{tk}:\n"
            "\t@rpath/libtcl9.0.dylib (compatibility version 9.0.0, current version 9.0.0)\n"
            "\t/usr/lib/libSystem.B.dylib (compatibility version 1.0.0, current version 1351.0.0)\n"
        ),
        ("-l", tk.name): _ok(_lc_build_version("11.0") + _lc_rpath("@loader_path/../..")),
        ("-D", tcl.name): _ok(f"{tcl}:\n@rpath/libtcl9.0.dylib\n"),
        ("-L", tcl.name): _ok(
            f"{tcl}:\n"
            "\t@rpath/libtcl9.0.dylib (compatibility version 9.0.0, current version 9.0.0)\n"
            "\t/usr/lib/libSystem.B.dylib (compatibility version 1.0.0, current version 1351.0.0)\n"
        ),
        ("-l", tcl.name): _ok(_lc_build_version("11.0")),
    }
    monkeypatch.setattr(build_binary.subprocess, "run", _fake_otool(responses))
    assert build_binary.check_macos_portability(tmp_path) == 2

    responses[("-l", tk.name)] = _ok(
        _lc_build_version("11.0") + _lc_rpath("/usr/local/opt/openssl@3/lib")
    )
    with pytest.raises(ValueError, match=re.escape("@rpath/libtcl9.0.dylib")):
        build_binary.check_macos_portability(tmp_path)


@pytest.mark.parametrize(
    ("otool_l", "expected"),
    [
        (_lc_build_version("15.0"), "15.0"),
        (_lc_build_version("11.1"), "11.1"),
        (_lc_version_min_macosx("12.0"), "12.0"),
    ],
)
def test_macho_portability_rejects_minos_above_macos_floor(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    otool_l: str,
    expected: str,
) -> None:
    so = tmp_path / "ext.so"
    so.write_bytes(MACHO_64_LE)

    responses = {
        ("-D", so.name): _ok(f"{so}:\n"),
        ("-L", so.name): _ok(
            f"{so}:\n\t/usr/lib/libSystem.B.dylib "
            "(compatibility version 1.0.0, current version 1351.0.0)\n"
        ),
        ("-l", so.name): _ok(otool_l),
    }
    monkeypatch.setattr(build_binary.subprocess, "run", _fake_otool(responses))

    with pytest.raises(ValueError) as exc_info:
        build_binary.check_macos_portability(tmp_path)

    assert expected in str(exc_info.value)
    assert "11.0" in str(exc_info.value)


def test_macho_portability_requires_machos_and_surfaces_otool_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(ValueError, match="no Mach-O"):
        build_binary.check_macos_portability(tmp_path, require_machos=True)
    assert build_binary.check_macos_portability(tmp_path, require_machos=False) == 0

    so = tmp_path / "broken.so"
    so.write_bytes(MACHO_64_LE)
    monkeypatch.setattr(
        build_binary.subprocess,
        "run",
        lambda cmd, **_kwargs: subprocess.CompletedProcess(
            cmd, 1, stdout="", stderr="otool: unreadable"
        ),
    )
    with pytest.raises(ValueError, match="otool"):
        build_binary.check_macos_portability(tmp_path)


def test_build_binary_imports_exercise_engine_server_and_cryptography_mlkem() -> None:
    assert "kollabor_engine.server" in build_binary.IMPORTS
    assert "cryptography.hazmat.bindings" in build_binary.IMPORTS
    assert "MLKEM768PublicKey" in build_binary.IMPORTS


def test_build_binary_sets_macos_deployment_target_and_preserves_openssl_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "wheels"
    folder.mkdir()
    wheel = folder / "kollab-0.34.0-py3-none-any.whl"
    wheel.write_bytes(b"wheel")
    out = tmp_path / "out"
    calls: list[dict[str, Any]] = []

    monkeypatch.setattr(build_binary.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(build_binary.platform, "machine", lambda: "x86_64")
    monkeypatch.delenv("MACOSX_DEPLOYMENT_TARGET", raising=False)
    monkeypatch.setenv("OPENSSL_DIR", "/tmp/static-openssl")
    monkeypatch.setenv("OPENSSL_STATIC", "1")
    monkeypatch.setattr(build_binary, "floor_platform", lambda path: path)

    def run(command: list[str], **kwargs: Any) -> None:
        calls.append(kwargs)
        output = Path(command[command.index("--output-file") + 1])
        scie = output.with_name(build_binary.binary_filename())
        scie.write_bytes(b"scie")
        scie.with_name(scie.name + ".sha256").write_text("sum")

    monkeypatch.setattr(build_binary, "run", run)

    build_binary.build([wheel], out, tmp_path)

    assert len(calls) == 1
    env = calls[0]["env"]
    assert env["MACOSX_DEPLOYMENT_TARGET"] == "11.0"
    assert env["OPENSSL_DIR"] == "/tmp/static-openssl"
    assert env["OPENSSL_STATIC"] == "1"


def test_check_macos_binary_portability_audits_scie_runtime_prefixes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    venv = tmp_path / "venv"
    cpython = tmp_path / "cpython"
    venv.mkdir()
    cpython.mkdir()
    audited: list[Path] = []
    seen_snippets: list[str] = []

    def fake_probe(cmd: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        snippet = cmd[cmd.index("-c") + 1]
        compile(snippet, "<scie-probe>", "exec")
        seen_snippets.append(snippet)
        return subprocess.CompletedProcess(
            cmd, 0, stdout=json.dumps([str(venv), str(cpython)]), stderr=""
        )

    monkeypatch.setattr(build_binary.subprocess, "run", fake_probe)
    monkeypatch.setattr(
        build_binary,
        "check_macos_portability",
        lambda root, **kwargs: audited.append(root) or 1,
    )

    total = build_binary.check_macos_binary_portability(tmp_path / "kollab-macos-x86_64")

    assert len(seen_snippets) == 1
    assert audited == [venv, cpython]
    assert total == 2

    monkeypatch.setattr(
        build_binary,
        "check_macos_portability",
        lambda root, **kwargs: 0,
    )
    with pytest.raises(ValueError, match="contained no Mach-O binaries"):
        build_binary.check_macos_binary_portability(tmp_path / "kollab-macos-x86_64")


def test_smoke_runs_macos_portability_check_on_darwin_and_fails_on_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    binary = tmp_path / "kollab-macos-x86_64"
    calls = 0

    def fake_run(command: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        nonlocal calls
        calls += 1
        if calls == 1:
            return subprocess.CompletedProcess(
                command, 0, stdout="Build: main @ aaaaaaaa\nkollab 0.34.0\n", stderr=""
            )
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(build_binary.subprocess, "run", fake_run)
    monkeypatch.setattr(build_binary.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(
        build_binary,
        "check_macos_binary_portability",
        lambda _binary: (_ for _ in ()).throw(ValueError("non-portable libssl.3.dylib")),
    )

    with pytest.raises(SystemExit, match="non-portable libssl.3.dylib"):
        build_binary.smoke(binary, "0.34.0", "Build: main @ aaaaaaaa")


def test_smoke_skips_macos_portability_check_on_linux(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    binary = tmp_path / "kollab-linux-x86_64"
    calls = 0

    def fake_run(command: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        nonlocal calls
        calls += 1
        if calls == 1:
            return subprocess.CompletedProcess(
                command, 0, stdout="Build: main @ aaaaaaaa\nkollab 0.34.0\n", stderr=""
            )
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(build_binary.subprocess, "run", fake_run)
    monkeypatch.setattr(build_binary.platform, "system", lambda: "Linux")
    monkeypatch.setattr(
        build_binary,
        "check_macos_binary_portability",
        lambda _binary: pytest.fail("macOS portability check must not run on Linux"),
    )

    build_binary.smoke(binary, "0.34.0", "Build: main @ aaaaaaaa")
    assert calls == 2


def test_desktop_release_unpack_runtime_invokes_macos_portability_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scripts import desktop_release as release
    from tests.unit.test_desktop_release import FAKE_PEX_TOOLS, fake_scie

    (tmp_path / "pyproject.toml").write_text('[project]\nversion = "1.2.3"\n')
    monkeypatch.setattr(release, "ROOT", tmp_path)
    source = tmp_path / "kollab-macos-x86_64"
    fake_scie(source)
    release.write_checksum(source)
    fake_tools = tmp_path / "fake-pex-tools"
    fake_tools.write_text(FAKE_PEX_TOOLS)
    fake_tools.chmod(0o755)
    monkeypatch.setattr(release, "PEX_TOOLS_CMD", (str(fake_tools),))
    monkeypatch.setattr(release.sys, "platform", "darwin")

    def reject(root: Path, **_kwargs: Any) -> int:
        raise ValueError(f"non-portable Mach-O under {root}")

    monkeypatch.setattr(release, "check_macos_portability", reject)

    with pytest.raises(ValueError, match="non-portable Mach-O"):
        release.unpack_runtime(source, tmp_path / "app-runtime-x86_64-apple-darwin")


def test_binaries_workflow_builds_static_openssl_for_macos_x86_64() -> None:
    workflow = yaml.safe_load(BINARIES_WORKFLOW.read_text(encoding="utf-8"))
    steps = workflow["jobs"]["build"]["steps"]

    openssl_idx, openssl_step = next(
        (i, step)
        for i, step in enumerate(steps)
        if step.get("name") == "Build static OpenSSL for macOS x86_64"
    )
    build_idx = next(
        i
        for i, step in enumerate(steps)
        if step.get("name") == "Build the binary and check that it runs"
    )
    assert openssl_idx < build_idx
    assert openssl_step["if"] == "matrix.platform == 'macos-x86_64'"
    env = openssl_step["env"]
    assert re.fullmatch(r"openssl-[0-9]+\.[0-9]+\.[0-9]+", env["OPENSSL_VERSION"])
    assert re.fullmatch(r"[0-9a-f]{64}", env["OPENSSL_SHA256"])

    run_script = openssl_step["run"]
    assert "shasum -a 256 -c" in run_script
    assert "--retry" in run_script
    assert "darwin64-x86_64-cc" in run_script
    assert "no-shared" in run_script
    assert "-mmacosx-version-min=11.0" in run_script
    assert "OPENSSL_DIR=" in run_script
    assert "OPENSSL_STATIC=1" in run_script
    assert "MACOSX_DEPLOYMENT_TARGET=11.0" in run_script
    assert '>> "$GITHUB_ENV"' in run_script

    syntax = subprocess.run(
        ["/bin/bash", "-n"], input=run_script, text=True, capture_output=True
    )
    assert syntax.returncode == 0, syntax.stderr


def test_binaries_workflow_verifies_signed_macos_app_engine_and_portability() -> None:
    workflow = yaml.safe_load(BINARIES_WORKFLOW.read_text(encoding="utf-8"))
    steps = workflow["jobs"]["desktop"]["steps"]
    package = next(
        step
        for step in steps
        if step.get("name") == "Package unsigned desktop assets"
    )
    run_script = package["run"]

    assert "kollabor_engine.server" in run_script
    assert "cryptography.hazmat.bindings" in run_script
    assert "MLKEM768PublicKey" in run_script
    assert 'python scripts/build_binary.py --check-macos-portability "$APP"' in run_script

    syntax = subprocess.run(
        ["/bin/bash", "-n"], input=run_script, text=True, capture_output=True
    )
    assert syntax.returncode == 0, syntax.stderr
