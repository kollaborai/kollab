"""Uninstalling Kollab must leave similarly named AppImages alone (#2780)."""

import sys
from pathlib import Path

import pytest

from unit.test_issue_2780_uninstall_scripts import Sandbox, run_sh


@pytest.mark.skipif(sys.platform != "linux", reason="Linux AppImage paths")
def test_unrelated_appimage_with_kollab_prefix_is_left_alone(tmp_path: Path) -> None:
    box = Sandbox(tmp_path)
    decoy = box.make("Downloads/Kollaboration-Preview.AppImage")

    result = run_sh(box, "--yes")

    assert result.returncode == 0, result.stdout + result.stderr
    assert decoy.exists(), result.stdout + result.stderr
