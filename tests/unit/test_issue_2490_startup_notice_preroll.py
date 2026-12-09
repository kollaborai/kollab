"""Keep the startup notice outside the scripted release demo."""
import importlib.util
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("release_demo_runner", ROOT / "scripts/readme_shots/run.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


def test_video_encoding_starts_after_startup_notice(tmp_path, monkeypatch):
    pytest.importorskip("PIL")
    from PIL import Image

    raw = tmp_path / "raw.webm"
    raw.write_bytes(b"recorded video")
    commands = []

    def fake_run(command, *args, **kwargs):
        commands.append(command)
        if "-frames:v" in command:
            Image.new("RGB", (1280, 800), "black").save(command[-1])
        elif command[0] == "ffmpeg" and command[-1].endswith((".mp4", ".webm")):
            Path(command[-1]).write_bytes(b"encoded video")
        return subprocess.CompletedProcess(command, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(subprocess, "run", fake_run)
    runner.encode_story_video(raw, tmp_path, start=2.0)

    assert commands[0][commands[0].index("-ss") + 1] == "2.000"
