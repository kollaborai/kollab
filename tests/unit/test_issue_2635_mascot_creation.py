"""Issue #2635: the mascot-creation skill and `kollab --mascot new|install`.

Everything runs in a temp HOME; the starters are the bundled examples in bundles/mascots/examples/.
"""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from kollabor_engine.mascots import build_catalog

from kollabor.apps.service import install_mascot_package, new_mascot_folder, read_mascot_package
from kollabor.cli import _mascot_cli

REPO = Path(__file__).resolve().parents[2]
EXAMPLES = REPO / "bundles" / "mascots" / "examples"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    return tmp_path


def test_a_starter_is_copied_with_every_id_renamed(tmp_path):
    folder = tmp_path / "stomper"
    assert new_mascot_folder("clay-walker", folder, EXAMPLES) == "local.stomper"
    names = sorted(path.name for path in folder.iterdir())
    assert "local.stomper.json" in names and "local.stomper-headwear.json" in names
    assert not [name for name in names if "clay-walker" in name]
    for text_file in ("author.mjs", "draw-poster.py", "local.stomper.json", "local.stomper-headwear.json"):
        assert "local.clay-walker" not in (folder / text_file).read_text(encoding="utf-8")
    assert (folder / "body.glb").read_bytes() == (EXAMPLES / "clay-walker" / "body.glb").read_bytes()
    assert (folder / ".git").is_dir() or shutil.which("git") is None
    assert {manifest["id"] for _, _, manifest in read_mascot_package(folder)} == {
        "local.stomper",
        "local.stomper-headwear",
    }


@pytest.mark.parametrize(
    ("starter", "name", "message"),
    [
        ("nope", "fine", "no starter named nope"),
        ("puddle", "Bad_Name", "lowercase letters, digits and dashes"),
        ("puddle", "123", "starts with a letter"),  # clean-room review of 6e563ca78: local.123 cannot install
    ],
)
def test_a_bad_starter_or_name_is_refused(tmp_path, starter, name, message):
    with pytest.raises(ValueError, match=message):
        new_mascot_folder(starter, tmp_path / name, EXAMPLES)
    assert not (tmp_path / name).exists()


def test_a_folder_with_files_is_never_overwritten(tmp_path):
    folder = tmp_path / "blob"
    folder.mkdir()
    (folder / "notes.txt").write_text("mine", encoding="utf-8")
    with pytest.raises(ValueError, match="not empty"):
        new_mascot_folder("puddle", folder, EXAMPLES)
    assert [path.name for path in folder.iterdir()] == ["notes.txt"]


def test_install_lists_the_new_mascots_and_a_rebuild_replaces_them(tmp_path):
    library = tmp_path / "library"
    for starter, name in (("puddle", "blob"), ("hamburger-hat", "beanie"), ("clay-walker", "stomper")):
        new_mascot_folder(starter, tmp_path / name, EXAMPLES)
        install_mascot_package(read_mascot_package(tmp_path / name), library)
    snapshot = build_catalog(library)
    assert snapshot.errors == ()
    assert [item["id"] for item in snapshot.items] == [
        "local.beanie",
        "local.blob",
        "local.stomper",
        "local.stomper-headwear",
    ]

    manifest_path = tmp_path / "blob" / "local.blob.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["label"] = "Blob"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    install_mascot_package(read_mascot_package(tmp_path / "blob"), library)
    labels = {item["id"]: item["label"] for item in build_catalog(library).items}
    assert labels["local.blob"] == "Blob"


def test_an_invalid_package_names_the_field_and_installs_nothing(tmp_path):
    library = tmp_path / "library"
    new_mascot_folder("puddle", tmp_path / "blob", EXAMPLES)
    manifest_path = tmp_path / "blob" / "local.blob.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["visual"]["activities"]["idle"]["frames"][0]["durationMs"] = 5
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    field = r"visual\.activities\.idle\.frames\[0\]\.durationMs"
    with pytest.raises(ValueError, match=rf"local\.blob\.json: \w+ at {field}"):
        install_mascot_package(read_mascot_package(tmp_path / "blob"), library)
    leftovers = [path for path in library.rglob("*") if path.is_file()] if library.exists() else []
    assert leftovers == []


def test_the_command_copies_installs_and_reports_errors(home, capsys):
    folder = home / "kollab-mascots" / "sprout"
    assert _mascot_cli(["new", "puddle", str(folder)]) == 0
    assert _mascot_cli(["install", str(folder)]) == 0
    out = capsys.readouterr().out
    assert "as local.sprout" in out and "Installed local.sprout. Pick it in Agent Settings, under Appearance." in out
    assert (home / ".kollab" / "mascots" / "characters" / "local.sprout.json").is_file()

    assert _mascot_cli(["install", str(home / "empty")]) == 1
    assert _mascot_cli(["new", "puddle"]) == 2
    err = capsys.readouterr().err
    assert "Error:" in err and "Usage: kollab --mascot new" in err


def test_every_bundled_agent_lists_the_skill():
    for agent_json in sorted((REPO / "bundles" / "agents").glob("*/agent.json")):
        skills = json.loads(agent_json.read_text(encoding="utf-8")).get("skills")
        if isinstance(skills, list) and skills != ["*"]:
            assert "mascot-creation" in skills, agent_json.parent.name


def test_the_skill_passes_the_bundled_skill_validator():
    result = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "validate_bundled_agent_skills.py")],
        capture_output=True,
        text=True,
        cwd=REPO,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert (REPO / "bundles" / "skills" / "mascot-creation" / "SKILL.md").is_file()
