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


@pytest.mark.parametrize("field,name", [
    ("poster", "../../escape.png"),
    ("poster", "/absolute.png"),
    ("poster", "sub\\escape.png"),
    ("poster", "bad..png"),
    ("poster", "missing.png"),
    ("visual.model", "../body.glb"),
    ("visual.model", "linked.glb"),
])
def test_unsafe_assets_are_rejected_before_install(tmp_path, field, name):
    folder = tmp_path / "blob"
    new_mascot_folder("clay-walker", folder, EXAMPLES)
    manifest_path = folder / "local.blob.json"
    manifest = json.loads(manifest_path.read_text())
    if field == "poster":
        manifest["poster"] = name
    else:
        manifest["visual"]["model"] = name
    if name == "linked.glb":
        (folder / name).symlink_to(folder / "body.glb")
    manifest_path.write_text(json.dumps(manifest))
    library = tmp_path / "library"
    with pytest.raises(ValueError) as exc:
        install_mascot_package(read_mascot_package(folder), library)
    assert manifest_path.name in str(exc.value) and field in str(exc.value)
    assert not [p for p in library.rglob("*") if p.is_file()] if library.exists() else True
    assert not (tmp_path / "escape.png").exists()


def test_unknown_kind_rejects_whole_package(home, capsys):
    folder = home / "blob"
    new_mascot_folder("clay-walker", folder, EXAMPLES)
    path = folder / "local.blob.json"
    manifest = json.loads(path.read_text())
    manifest["kind"] = "charcter"
    path.write_text(json.dumps(manifest))
    assert _mascot_cli(["install", str(folder)]) == 1
    error = capsys.readouterr().err
    assert path.name in error and "kind" in error
    assert not list((home / ".kollab" / "mascots").rglob("*.json"))


@pytest.mark.parametrize("bad_id", [None, 42, [], "../../escape"])
def test_bad_id_reports_file_and_field(home, capsys, bad_id):
    folder = home / "blob"
    new_mascot_folder("puddle", folder, EXAMPLES)
    path = folder / "local.blob.json"
    manifest = json.loads(path.read_text())
    if bad_id is None:
        del manifest["id"]
    else:
        manifest["id"] = bad_id
    path.write_text(json.dumps(manifest))
    assert _mascot_cli(["install", str(folder)]) == 1
    error = capsys.readouterr().err
    assert path.name in error and "id" in error
    assert not list((home / ".kollab" / "mascots").rglob("*.json"))


def test_bad_json_reports_filename(home, capsys):
    folder = home / "blob"
    new_mascot_folder("puddle", folder, EXAMPLES)
    path = folder / "local.blob.json"
    path.write_text('{"kind":')
    assert _mascot_cli(["install", str(folder)]) == 1
    assert path.name in capsys.readouterr().err
    assert not list((home / ".kollab" / "mascots").rglob("*.json"))


@pytest.mark.parametrize("fail_at", [2, 3, 4])
def test_failed_reinstall_restores_entire_library(tmp_path, monkeypatch, fail_at):
    from kollabor.apps import service

    folder = tmp_path / "blob"
    library = tmp_path / "library"
    new_mascot_folder("puddle", folder, EXAMPLES)
    install_mascot_package(read_mascot_package(folder), library)
    before = {p.relative_to(library): p.read_bytes() for p in library.rglob("*") if p.is_file()}
    path = folder / "local.blob.json"
    manifest = json.loads(path.read_text())
    manifest["label"] = "Changed"
    path.write_text(json.dumps(manifest))
    original = service.os.replace
    calls = 0

    def fail_move(source, target):
        nonlocal calls
        calls += 1
        if calls == fail_at:
            raise OSError("injected move failure")
        return original(source, target)

    monkeypatch.setattr(service.os, "replace", fail_move)
    with pytest.raises(OSError, match="injected move failure"):
        install_mascot_package(read_mascot_package(folder), library)
    after = {p.relative_to(library): p.read_bytes() for p in library.rglob("*") if p.is_file()}
    assert before == after


def test_authoring_docs_explain_name_limit_and_git_init():
    skill = (REPO / "bundles/skills/mascot-creation/SKILL.md").read_text()
    guide = (REPO / "docs/guides/make-your-own-mascot.md").read_text()
    for document in (skill, guide):
        assert "40 characters" in document
        assert "git init -q" in document


@pytest.mark.parametrize("destination", ["library", "characters", "parts", "assets", "assets/local.blob"])
@pytest.mark.parametrize("obstruction", ["symlink", "file"])
def test_install_refuses_unsafe_destination_folders(tmp_path, destination, obstruction):
    folder = tmp_path / "blob"
    new_mascot_folder("clay-walker", folder, EXAMPLES)
    package = read_mascot_package(folder)
    library = tmp_path / "library"
    target = library if destination == "library" else library / destination
    target.parent.mkdir(parents=True, exist_ok=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep").write_text("untouched")
    if obstruction == "symlink":
        target.symlink_to(outside, target_is_directory=True)
    else:
        target.write_text("untouched")
    before = sorted(str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*"))
    with pytest.raises(ValueError, match=target.name):
        install_mascot_package(package, library)
    assert sorted(str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*")) == before
    assert [p.name for p in outside.iterdir()] == ["keep"]
    assert (outside / "keep").read_text() == "untouched"


def test_install_rolls_back_when_real_catalog_exceeds_entry_limit(tmp_path):
    folder = tmp_path / "zzz"
    new_mascot_folder("puddle", folder, EXAMPLES)
    library = tmp_path / "library"
    parts = library / "parts"
    parts.mkdir(parents=True)
    template = json.loads((EXAMPLES / "hamburger-hat" / "local.hamburger-hat.json").read_text())
    for index in range(256):
        item = {**template, "id": f"local.existing-{index:03d}"}
        (parts / f"local.existing-{index:03d}.json").write_text(json.dumps(item))
    assert len(build_catalog(library).items) == 256
    before = {p.relative_to(library): p.read_bytes() for p in library.rglob("*") if p.is_file()}
    before_dirs = {p.relative_to(library) for p in library.rglob("*") if p.is_dir()}
    with pytest.raises(ValueError, match="too_many_entries"):
        install_mascot_package(read_mascot_package(folder), library)
    assert {p.relative_to(library): p.read_bytes() for p in library.rglob("*") if p.is_file()} == before
    assert {p.relative_to(library) for p in library.rglob("*") if p.is_dir()} == before_dirs


def test_skill_explains_offline_poster_fallback():
    skill = (REPO / "bundles/skills/mascot-creation/SKILL.md").read_text()
    assert "missing `offline` activity shows the poster" in skill


def test_install_rolls_back_when_real_catalog_exceeds_asset_budget(tmp_path, monkeypatch):
    from kollabor_engine.mascots import catalog

    library = tmp_path / "library"
    for name in ("blob", "zzz"):
        new_mascot_folder("puddle", tmp_path / name, EXAMPLES)
    install_mascot_package(read_mascot_package(tmp_path / "blob"), library)
    before = {p.relative_to(library): p.read_bytes() for p in library.rglob("*") if p.is_file()}
    before_dirs = {p.relative_to(library) for p in library.rglob("*") if p.is_dir()}
    monkeypatch.setattr(catalog, "MAX_CATALOG_ASSET_BYTES", (tmp_path / "blob" / "poster.png").stat().st_size)
    with pytest.raises(ValueError, match="catalog_asset_budget"):
        install_mascot_package(read_mascot_package(tmp_path / "zzz"), library)
    assert {p.relative_to(library): p.read_bytes() for p in library.rglob("*") if p.is_file()} == before
    assert {p.relative_to(library) for p in library.rglob("*") if p.is_dir()} == before_dirs


# Clean-room review round 4, on 8e1643e51.
def test_install_rolls_back_when_it_pushes_an_existing_mascot_out(tmp_path, monkeypatch):
    from kollabor_engine.mascots import catalog

    library = tmp_path / "library"
    for name in ("zzz", "aaa"):
        new_mascot_folder("puddle", tmp_path / name, EXAMPLES)
    install_mascot_package(read_mascot_package(tmp_path / "zzz"), library)
    before = {p.relative_to(library): p.read_bytes() for p in library.rglob("*") if p.is_file()}
    monkeypatch.setattr(catalog, "MAX_CATALOG_ASSET_BYTES", (tmp_path / "zzz" / "poster.png").stat().st_size)
    with pytest.raises(ValueError, match="catalog_asset_budget"):
        install_mascot_package(read_mascot_package(tmp_path / "aaa"), library)
    assert {p.relative_to(library): p.read_bytes() for p in library.rglob("*") if p.is_file()} == before


def test_a_failed_staging_folder_leaves_no_new_library(tmp_path, monkeypatch):
    import tempfile

    new_mascot_folder("puddle", tmp_path / "blob", EXAMPLES)
    library = tmp_path / "library"

    def refuse(*args, **kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(tempfile, "mkdtemp", refuse)
    with pytest.raises(OSError):
        install_mascot_package(read_mascot_package(tmp_path / "blob"), library)
    assert not library.exists()


def test_docs_explain_anchor_holding_and_schema_refusals():
    skill = (REPO / "bundles/skills/mascot-creation/SKILL.md").read_text()
    guide = (REPO / "docs/guides/make-your-own-mascot.md").read_text()
    assert "keeps the last anchor set earlier in its activity" in skill
    assert "at schema" in skill
    assert "`schema`" in guide


# Clean-room review round 5, on fdcb54227: the guide never said to redraw the poster after editing a character.
def test_guide_says_to_redraw_the_poster():
    guide = (REPO / "docs/guides/make-your-own-mascot.md").read_text()
    assert "python3 draw-poster.py poster.png" in guide


def test_skill_lists_every_activity_the_catalog_accepts():
    from kollabor_engine.mascots.catalog import _ACTIVITIES

    line = next(
        line
        for line in (REPO / "bundles/skills/mascot-creation/SKILL.md").read_text().splitlines()
        if line.startswith("- `activities` holds `idle`")
    )
    paragraph = (REPO / "bundles/skills/mascot-creation/SKILL.md").read_text().split(line, 1)[1].split("\n- ", 1)[0]
    assert {name for name in _ACTIVITIES if f"`{name}`" not in line + paragraph} == set()


def test_an_id_longer_than_the_catalog_allows_is_refused_by_name(home, capsys):
    folder = home / "blob"
    new_mascot_folder("puddle", folder, EXAMPLES)
    path = folder / "local.blob.json"
    manifest = json.loads(path.read_text())
    manifest["id"] = "local." + "a" * 300
    path.write_text(json.dumps(manifest))

    assert _mascot_cli(["install", str(folder)]) == 1

    assert f"{path.name}: invalid_id at id" in capsys.readouterr().err
    assert not (home / ".kollab" / "mascots").exists() or not list((home / ".kollab" / "mascots").rglob("*"))


def test_an_old_error_in_the_other_folder_does_not_block_an_install(tmp_path):
    library = tmp_path / "mascots"
    (library / "parts").mkdir(parents=True)
    broken = library / "parts" / "local.blob.json"
    broken.write_text("{bad json", encoding="utf-8")
    folder = tmp_path / "blob"
    new_mascot_folder("puddle", folder, EXAMPLES)

    install_mascot_package(read_mascot_package(folder), library)

    assert (library / "characters" / "local.blob.json").is_file()
    assert broken.read_text(encoding="utf-8") == "{bad json"
    assert "local.blob" in [item["id"] for item in build_catalog(library).items]


def test_a_manifest_named_like_an_npm_file_is_explained(tmp_path):
    folder = tmp_path / "beanie"
    new_mascot_folder("puddle", folder, EXAMPLES)
    (folder / "local.beanie.json").rename(folder / "package.json")

    with pytest.raises(ValueError, match=r"package\.json and package-lock\.json are npm files"):
        read_mascot_package(folder) or install_mascot_package([], tmp_path / "mascots")


def test_a_long_manifest_name_still_reports_its_file_code_and_field(tmp_path):
    """Review round 15: the engine cuts a diagnostic's file name to 128 characters, and the error must survive that."""
    folder = tmp_path / "long"
    folder.mkdir()
    name = "x" * 125 + ".json"
    shutil.copyfile(EXAMPLES / "hamburger-hat" / "local.hamburger-hat.json", folder / name)
    with pytest.raises(ValueError, match=rf"{name[:128]}: filename_mismatch at id"):
        install_mascot_package(read_mascot_package(folder), tmp_path / "library")


def test_broken_json_reports_its_file_code_and_field(tmp_path):
    """Review round 16: bad JSON is reported like the engine's diagnostics, with the manifest field."""
    folder = tmp_path / "broken"
    folder.mkdir()
    (folder / "broken.json").write_text("{broken", encoding="utf-8")
    with pytest.raises(ValueError, match=r"^broken\.json: invalid_json at manifest \("):
        read_mascot_package(folder)
