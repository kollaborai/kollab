"""#2345: OpenCode and Antigravity CLI run their own ACP server (`opencode acp`, `agy acp`)."""

from kollabor_engine.routes.profiles import _acp_install_command, _safe_acp_adapter
from kollabor_engine.routes import profiles


def test_opencode_and_antigravity_report_a_fixed_label():
    assert _safe_acp_adapter(["opencode", "acp"]) == "opencode"
    assert _safe_acp_adapter(["/usr/bin/agy", "acp"]) == "agy"


def test_without_the_acp_subcommand_they_stay_unnamed():
    assert _safe_acp_adapter(["opencode", "run"]) == "ACP adapter configured"
    assert _safe_acp_adapter(["agy"]) == "ACP adapter configured"


def test_acp_must_be_the_first_argument_to_get_a_harness_label():
    assert _safe_acp_adapter(["opencode", "run", "acp"]) == "ACP adapter configured"
    assert _safe_acp_adapter(["agy", "login", "acp"]) == "ACP adapter configured"


def test_a_missing_opencode_gets_its_documented_install_command():
    # From opencode.ai/docs; the Antigravity CLI publishes no npm install, so it gets none.
    assert _acp_install_command(["opencode", "acp"]) == "npm install -g @opencode/cli"
    assert _acp_install_command(["agy", "acp"]) is None


def test_windows_cli_executable_suffixes_keep_their_fixed_labels_and_install_hint():
    opencode = [r"C:\Program Files\OpenCode\opencode.exe", "acp"]
    antigravity = [r"C:\Users\Marco\AppData\Local\agy.exe", "acp"]
    assert _safe_acp_adapter(opencode) == "opencode"
    assert _safe_acp_adapter(antigravity) == "agy"
    assert _acp_install_command(opencode) == "npm install -g @opencode/cli"


def test_windows_runtime_does_not_suggest_unsupported_opencode_npm_install(monkeypatch):
    assert _acp_install_command(["opencode", "acp"]) == "npm install -g @opencode/cli"
    monkeypatch.setattr(profiles.os, "name", "nt")

    assert _acp_install_command([r"C:\Program Files\OpenCode\opencode.exe", "acp"]) is None
