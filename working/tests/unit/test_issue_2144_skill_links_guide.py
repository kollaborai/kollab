"""#2144: the mascot-creation skill links the Make Your Own Mascot guide, as the Apps rows do."""

import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
GUIDE = "https://github.com/kollaborai/kollab/blob/main/docs/guides/make-your-own-mascot.md"


def test_skill_links_the_guide_the_apps_rows_link():
    apps = json.loads((REPO / "bundles/data/apps.json").read_text())
    mascots = [row for row in apps["apps"] if row.get("kind") == "mascot"]
    assert mascots and all(row.get("homepage") == GUIDE for row in mascots)
    assert (REPO / "docs/guides/make-your-own-mascot.md").is_file()
    assert f"[Make Your Own Mascot]({GUIDE})" in (REPO / "bundles/skills/mascot-creation/SKILL.md").read_text()
