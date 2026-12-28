"""The release demo must be real encoded video, trimmed and tied to its manifest."""
import hashlib
import importlib.util
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('release_demo_runner', ROOT / 'scripts/readme_shots/run.py')
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


@pytest.mark.skipif(not shutil.which('ffmpeg') or not shutil.which('ffprobe') or not shutil.which('tesseract'), reason='ffmpeg, ffprobe and tesseract required')
def test_video_encoding_trims_and_records_hashes(tmp_path):
    pytest.importorskip('PIL')
    raw = tmp_path / 'raw.webm'
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc=size=1280x800:rate=10', '-t', '3', '-c:v', 'libvpx-vp9', str(raw)], check=True)
    runner.encode_story_video(raw, tmp_path, 2.0)
    (tmp_path / 'manifest.json').write_text(json.dumps({'commit': 'a' * 40, 'files': []}))
    runner.add_video_manifest(tmp_path)
    for entry in json.loads((tmp_path / 'manifest.json').read_text())['video']:
        data = (tmp_path / entry['file']).read_bytes()
        assert entry['bytes'] == len(data)
        assert entry['sha256'] == hashlib.sha256(data).hexdigest()
    duration = float(subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'default=nw=1:nk=1', str(tmp_path / 'app-demo.mp4')], text=True))
    assert 1 < duration < 2.5
    runner.encode_story_video(raw, tmp_path, 0.0, [(1.0, 2.0)])
    trimmed = float(subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'default=nw=1:nk=1', str(tmp_path / 'app-demo.mp4')], text=True))
    assert 1 < trimmed < 2.5
