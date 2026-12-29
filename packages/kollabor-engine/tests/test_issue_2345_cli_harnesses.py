"""#2345: OpenCode and Antigravity CLI run their own ACP server (`opencode acp`, `agy acp`)."""

from kollabor_engine.routes import profiles
from kollabor_engine.routes.profiles import _acp_install_command, _safe_acp_adapter


def test_opencode_and_antigravity_report_a_fixed_label():
    assert _safe_acp_adapter(["opencode", "acp"]) == "opencode"
    assert _safe_acp_adapter(["/usr/bin/agy", "acp"]) == "agy"


def test_without_the_acp_subcommand_they_stay_unnamed():
    assert _safe_acp_adapter(["opencode", "run"]) == "ACP adapter configured"
    assert _safe_acp_adapter(["agy"]) == "ACP adapter configured"


def test_acp_must_be_the_first_argument_to_get_a_harness_label():
    assert _safe_acp_adapter(["opencode", "run", "acp"]) == "ACP adapter configured"
    assert _safe_acp_adapter(["agy", "login", "acp"]) == "ACP adapter configured"


def test_opencode_install_is_available_as_a_builtin():
    assert profiles._acp_installable_adapter(["opencode", "acp"]) == "opencode"
    assert _acp_install_command(["agy", "acp"]) is None


def test_windows_cli_executable_suffixes_keep_their_fixed_labels():
    opencode = [r"C:\Program Files\OpenCode\opencode.exe", "acp"]
    antigravity = [r"C:\Users\dev\AppData\Local\agy.exe", "acp"]
    assert _safe_acp_adapter(opencode) == "opencode"
    assert _safe_acp_adapter(antigravity) == "agy"


def test_opencode_installs_missing_runtime_and_reuses_adapter(monkeypatch, tmp_path):
    import subprocess
    from pathlib import Path

    from kollabor.llm import node_runtime

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(node_runtime, "find_node", lambda: "")
    monkeypatch.setattr(node_runtime, "install_node", lambda: "/runtime/bin/node")
    monkeypatch.setattr(node_runtime, "find_npm", lambda node: "/runtime/bin/npm")
    calls = []

    def run(argv, **kwargs):
        calls.append(argv)
        binary = tmp_path / ".local/share/kollab/acp-adapters/opencode-1.19.6/node_modules/.bin/opencode"
        binary.parent.mkdir(parents=True, exist_ok=True)
        binary.write_text("#!/bin/sh\n")
        binary.chmod(0o755)
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(subprocess, "run", run)
    assert profiles._run_acp_install("opencode")["success"]
    assert profiles._run_acp_install("opencode")["success"]
    assert len(calls) == 1
    assert calls[0][-1] == "opencode-ai@1.19.6"


def test_opencode_runtime_failure_is_reported(monkeypatch, tmp_path):
    from pathlib import Path

    from kollabor.llm import node_runtime

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(node_runtime, "find_node", lambda: "")

    def fail():
        raise node_runtime.NodeInstallError("offline")

    monkeypatch.setattr(node_runtime, "install_node", fail)
    result = profiles._run_acp_install("opencode")
    assert result["success"] is False
    assert result["error"] == "install_failed"
