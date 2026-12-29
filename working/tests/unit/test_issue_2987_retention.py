import json
import time

import pytest

from kollabor.cli import parse_arguments
from kollabor_config.config_utils import encode_project_path
from kollabor_config.projects_sweep import (
    TRASH_DIR_NAME,
    TRASH_META_FILE,
    build_sweep_plan,
    run_projects_sweep,
)


def test_negative_retention_rejects_execute_and_preserves_archive(tmp_path):
    root = tmp_path / "projects"
    trash = root / TRASH_DIR_NAME
    archive = trash / "archived-project"
    archive.mkdir(parents=True)
    data = archive / "data.txt"
    data.write_text("user data")
    source = tmp_path / "gone-workspace-unique"
    (trash / TRASH_META_FILE).write_text(json.dumps({
        archive.name: {
            "moved_at": time.time(),
            "decoded": str(source),
            "original_name": encode_project_path(source),
        }
    }))

    with pytest.raises(ValueError, match="retention_days.*non-negative"):
        run_projects_sweep(root, mode="execute", retention_days=-1)
    assert data.read_text() == "user data"


def test_negative_retention_rejected_even_when_root_missing(tmp_path):
    with pytest.raises(ValueError, match="retention_days.*non-negative"):
        build_sweep_plan(tmp_path / "missing", retention_days=-0.5)


def test_cli_rejects_negative_retention(capsys):
    with pytest.raises(SystemExit) as exc:
        parse_arguments(argv=["--cleanup-projects", "--execute", "--retention-days", "-1"])
    assert exc.value.code == 2
    assert "non-negative" in capsys.readouterr().err


def test_zero_retention_is_accepted(tmp_path):
    assert build_sweep_plan(tmp_path / "missing", retention_days=0).purges == []
    assert parse_arguments(argv=["--cleanup-projects", "--retention-days", "0"]).retention_days == 0
