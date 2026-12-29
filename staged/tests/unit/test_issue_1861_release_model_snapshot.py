"""The release review contract treats the model directory as a snapshot."""

from pathlib import Path

RELEASE_PROCESS = Path(__file__).resolve().parents[2] / "docs" / "release-process.md"


def test_release_review_accepts_validated_model_snapshot_after_source_drift():
    release_process = RELEASE_PROCESS.read_text()

    assert "reviewers do not rerun `--check` against the live catalogs" in release_process
    assert "run `python scripts/validate_models.py` against the committed snapshot" in release_process
    assert "subsequent source drift is for the next release" in release_process
