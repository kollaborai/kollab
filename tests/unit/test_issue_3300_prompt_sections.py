"""The prompt settings list follows each role's real include chain."""

from tests.unit.test_prompt_composition import RoutesTest


def test_libraries_count_only_sections_a_role_includes():
    tree = RoutesTest()
    tree.setUp()
    try:
        base = tree.tmp / "agents" / "_base"
        (base / "packs").mkdir()
        (base / "packs" / "engineering.md").write_text(
            '<trender type="include" path="../sections/code-review.md" />\n', encoding="utf-8"
        )
        (base / "base_prompt.md").write_text(
            '<trender type="include" path="packs/engineering.md" />\n', encoding="utf-8"
        )
        from kollabor_engine.routes.prompts import get_walker

        get_walker().agent_manager.get_agent("coder").system_prompt = "A standalone role without shared sections."
        defaults = {s["key"]: s for s in tree.client.get("/prompts/libraries").json()["libraries"][0]["sections"]}
        assert "engineering" not in defaults
        assert defaults["code-review"]["used_by"] == 1
        assert tree.client.get("/prompts/coder/sections/code-review").status_code == 404
    finally:
        tree.tearDown()
