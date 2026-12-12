"""#2345: OpenCode and Antigravity CLI run their own ACP server (`opencode acp`, `agy acp`)."""

from kollabor_engine.routes.profiles import _acp_install_command, _safe_acp_adapter


def test_opencode_and_antigravity_report_a_fixed_label():
    assert _safe_acp_adapter(["opencode", "acp"]) == "opencode"
    assert _safe_acp_adapter(["/usr/bin/agy", "acp"]) == "agy"


def test_without_the_acp_subcommand_they_stay_unnamed():
    assert _safe_acp_adapter(["opencode", "run"]) == "ACP adapter configured"
    assert _safe_acp_adapter(["agy"]) == "ACP adapter configured"


def test_a_missing_opencode_gets_its_documented_install_command():
    # From opencode.ai/docs; the Antigravity CLI publishes no npm install, so it gets none.
    assert _acp_install_command(["opencode", "acp"]) == "npm install -g @opencode/cli"
    assert _acp_install_command(["agy", "acp"]) is None
