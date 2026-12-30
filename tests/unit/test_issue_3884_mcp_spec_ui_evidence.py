from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
SPEC = REPO_ROOT / "docs/specs/mcp-server-management.md"
SESSION_PANEL = (
    REPO_ROOT
    / "packages/kollabor-webui/frontend/src/components/shell/SessionPanel.tsx"
)


def test_mcp_current_evidence_lists_the_existing_ui_actions():
    spec = SPEC.read_text(encoding="utf-8")
    evidence = spec.split("## current evidence and gap", 1)[1].split(
        "\nAuthoritative implementation surfaces", 1
    )[0]
    ui_bullet = evidence.split(
        "- `packages/kollabor-webui/frontend/src/components/shell/SessionPanel.tsx`",
        1,
    )[1].split("\n- ", 1)[0]

    assert "listMcpServers()" in ui_bullet
    for action in ("add", "edit", "delete", "per-session connect/disconnect"):
        assert action in ui_bullet

    component = SESSION_PANEL.read_text(encoding="utf-8")
    for api_method in (
        "api.listMcpServers(",
        "api.createMcpServer(",
        "api.updateMcpServer(",
        "api.deleteMcpServer(",
    ):
        assert api_method in component
