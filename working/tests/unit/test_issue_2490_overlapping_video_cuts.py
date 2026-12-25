"""Regression coverage for large groups of overlapping video cut intervals."""
import importlib.util
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("release_demo_runner", ROOT / "scripts/readme_shots/run.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


@pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"),
    reason="ffmpeg and ffprobe required",
)
def test_many_overlapping_markup_intervals_still_encode(tmp_path, monkeypatch):
    pytest.importorskip("PIL")
    raw = tmp_path / "raw.webm"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x200:rate=5",
         "-t", "3", "-c:v", "libvpx-vp9", str(raw)],
        check=True,
    )

    intervals = [(0.2 + index * 0.01, 1.8 + index * 0.01) for index in range(100)]
    run = subprocess.run

    def run_without_ocr(command, *args, **kwargs):
        if command[0] == "tesseract":
            return subprocess.CompletedProcess(command, 0, stdout=b"", stderr=b"")
        return run(command, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", run_without_ocr)
    runner.encode_story_video(raw, tmp_path, 0, intervals)

    duration = float(
        subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
             str(tmp_path / "app-demo.mp4")],
            text=True,
        )
    )
    assert duration > 0
