"""Browser handoffs must not write authorization addresses into app logs."""

from pathlib import Path


def test_external_openers_do_not_log_urls_or_opener_errors():
    root = Path(__file__).resolve().parents[2]
    desktop = (root / "desktop/src-tauri/src/desktop.rs").read_text()
    phone = (root / "desktop/src-tauri/src/lib.rs").read_text()
    desktop_opener = desktop.split("pub(crate) fn open_external(", 1)[1].split("\n}\n", 1)[0]
    phone_opener = phone.split("fn open_outside(", 1)[1].split("\n}\n", 1)[0]
    for opener in (desktop_opener, phone_opener):
        for line in opener.splitlines():
            if "println!" in line:
                assert "{url}" not in line and "{error}" not in line
