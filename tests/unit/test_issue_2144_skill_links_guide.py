"""#2144: the mascot-creation skill links the Make Your Own Mascot guide, as the Apps rows do."""

import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
GUIDE = "https://github.com/kollaborai/kollab/blob/main/docs/guides/make-your-own-mascot.md"


def test_skill_links_the_guide_the_apps_rows_link():
    apps = json.loads((REPO / "bundles/data/apps.json").read_text())
    rows = apps if isinstance(apps, list) else next(v for v in apps.values() if isinstance(v, list))
    assert GUIDE in {row.get("homepage") for row in rows}
    assert (REPO / "docs/guides/make-your-own-mascot.md").is_file()
    assert f"[Make Your Own Mascot]({GUIDE})" in (REPO / "bundles/skills/mascot-creation/SKILL.md").read_text()
