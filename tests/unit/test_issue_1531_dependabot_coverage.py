"""Every manifest gets its updates, and an update that no required check builds is merged by hand (#1531)."""

import re
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
CONFIG = ROOT / ".github" / "dependabot.yml"
COVERED = {
    ("uv", "/"),
    ("pip", "/scripts/discovery"),
    ("pip", "/scripts/relay"),
    ("npm", "/packages/kollabor-webui/frontend"),
    ("github-actions", "/"),
    ("cargo", "/desktop/src-tauri"),
    ("docker", "/"),
    ("docker", "/scripts/review_computer"),
    ("docker", "/tests/docker/kill_switch"),
}


def _updates():
    return yaml.safe_load(CONFIG.read_text(encoding="utf-8"))["updates"]


def _dockerfiles():
    listed = subprocess.run(["git", "ls-files", "*Dockerfile"], cwd=ROOT, capture_output=True, text=True, check=True)
    return listed.stdout.split()


def test_no_entry_or_directory_gets_lost():
    pairs = {
        (entry["package-ecosystem"], directory)
        for entry in _updates()
        for directory in entry.get("directories") or [entry["directory"]]
    }
    assert pairs == COVERED
    folders = {"/" + path.rpartition("/")[0] for path in _dockerfiles()}
    assert folders == {directory for ecosystem, directory in COVERED if ecosystem == "docker"}


def test_a_new_python_image_gets_its_own_pull_request():
    docker = next(entry for entry in _updates() if entry["package-ecosystem"] == "docker")
    assert "python" in docker["groups"]["docker-minor-patch"].get("exclude-patterns", [])


def test_default_container_uses_the_declared_launch_runtime():
    # The root image is the launch runtime; the other images are test/tooling environments.
    image = re.compile(r"^(?:ARG PYTHON_IMAGE=|FROM )python:([\d.]+)", re.M)
    versions = {path: image.findall((ROOT / path).read_text(encoding="utf-8")) for path in _dockerfiles()}
    assert all(versions.values()), versions
    assert versions["Dockerfile"] == ["3.14"], versions


def test_the_merge_bot_leaves_what_no_required_check_builds_to_a_person():
    text = (WORKFLOWS / "auto-merge.yml").read_text(encoding="utf-8")
    manual = re.search(r"PR_GATES_MANUAL_PATHS \|\| '([^']+)'", text)[1].split(",")
    for path in [".github/workflows/ci.yml", "desktop/src-tauri/Cargo.lock", *_dockerfiles()]:
        assert path.startswith(tuple(manual)), path


def test_a_stale_lock_file_fails_the_run():
    texts = [path.read_text(encoding="utf-8") for path in WORKFLOWS.glob("*.yml")]
    syncs = [line for text in texts for line in re.findall(r"uv sync.*", text)]
    assert syncs and all("--locked" in line for line in syncs), syncs
