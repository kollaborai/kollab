"""A tapped web link reaches the phone app's shell, which opens it in the browser (#3379)."""

import json
import re
from pathlib import Path

SHELL = Path(__file__).resolve().parents[2] / "desktop/src-tauri"


def test_a_tapped_link_is_not_swallowed_by_the_opener_plugin() -> None:
    """The plugin's own click handler cancels the tap and calls a command the phone does not allow."""
    source = (SHELL / "src/lib.rs").read_text(encoding="utf-8")
    plugin = re.search(
        r"tauri_plugin_opener::(init\(\)|Builder::new\(\)[^;]*?\.build\(\))", source
    )
    assert plugin, "the phone app no longer has the opener plugin"
    allowed = json.loads(
        (SHELL / "capabilities/phone.json").read_text(encoding="utf-8")
    )["permissions"]

    assert "open_js_links_on_click(false)" in plugin[0] or {
        "opener:default",
        "opener:allow-open-url",
    } & set(allowed), "a tapped web link would do nothing"
