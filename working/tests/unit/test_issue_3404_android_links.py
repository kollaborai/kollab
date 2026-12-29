"""A tapped web link does not freeze the Android app (#3404)."""

import re
from pathlib import Path

SHELL = Path(__file__).resolve().parents[2] / "desktop/src-tauri/src/lib.rs"


def test_a_link_is_opened_from_another_thread() -> None:
    """The link handlers run on the main thread, and on Android open_url waits for that same thread."""
    source = SHELL.read_text(encoding="utf-8")
    calls = [match.start() for match in re.finditer(r"\.open_url\(", source)]
    assert calls, "the phone app no longer opens links in the browser"

    for call in calls:
        spawned = source.rfind("std::thread::spawn(", 0, call)
        assert (
            spawned != -1 and "});" not in source[spawned:call]
        ), "open_url is called on the main thread, line " + str(
            source.count("\n", 0, call) + 1
        )
