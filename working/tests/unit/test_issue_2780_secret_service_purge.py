"""Secret Service purge failures must make the uninstaller report failure."""

from __future__ import annotations

import sys

import pytest

from unit import test_issue_2780_uninstall_scripts as suite

pytestmark = pytest.mark.skipif(
    sys.platform == "win32", reason="the stubs are shell scripts"
)


def test_secret_service_clear_failure_is_reported(tmp_path) -> None:
    box = suite.Sandbox(tmp_path)
    secret_tool = box.bin / "secret-tool"
    secret_tool.write_text(
        '#!/bin/sh\ncase "$1" in search) echo entry;; clear) exit 19;; esac\n',
        encoding="utf-8",
    )
    secret_tool.chmod(0o755)
    # The Secret Service is Linux's keyring: on a Mac the script would ask the login keychain.
    uname = box.bin / "uname"
    uname.write_text("#!/bin/sh\necho Linux\n", encoding="utf-8")
    uname.chmod(0o755)

    result = suite.run_sh(box, "--yes", "--purge")

    assert result.returncode == 1, result.stdout + result.stderr
    assert "Failed:" in result.stdout
    assert "Kollab is uninstalled." not in result.stdout
