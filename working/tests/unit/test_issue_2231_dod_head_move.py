"""Issue #2231: a moving PR head on comment events is not a main verdict."""

import importlib.util
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "pr_gates_dod.py"
spec = importlib.util.spec_from_file_location("pr_gates_dod_issue_2231", SCRIPT)
pr_gates_dod = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = pr_gates_dod
spec.loader.exec_module(pr_gates_dod)


@pytest.mark.parametrize(
    ("event_name", "expected_exit"),
    (("issue_comment", 0), ("pull_request_target", 2)),
)
def test_moved_head_during_collection_is_neutral_only_for_comment_event(
    tmp_path, monkeypatch, capsys, event_name, expected_exit
):
    config = tmp_path / "gate.toml"
    config.write_text("[pr_gates.dod]\nenabled = true\nchecks = []\n")
    posted = []

    def moved_head(*_args, **_kwargs):
        raise RuntimeError("PR head changed while collecting facts; failing closed")

    monkeypatch.setattr(pr_gates_dod, "collect_pr_data", moved_head)
    monkeypatch.setattr(
        pr_gates_dod, "main_post_if_enabled", lambda *_args, **kwargs: posted.append(kwargs)
    )

    exit_code = pr_gates_dod.main(
        [
            "--repo",
            "o/r",
            "--pr",
            "1",
            "--config",
            str(config),
            "--post",
            "--event-name",
            event_name,
        ]
    )

    captured = capsys.readouterr()
    assert exit_code == expected_exit
    assert not posted
    if event_name == "issue_comment":
        assert "head changed during issue_comment" in captured.out
        assert not captured.err
    else:
        assert "PR head changed while collecting facts" in captured.err
