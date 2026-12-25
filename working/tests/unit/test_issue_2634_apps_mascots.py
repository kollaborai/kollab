"""Issue #2634: Apps installs and removes the bundled example mascots.

Everything runs in a temp HOME. The example packages are copied from bundles/mascots/examples/,
and the engine's own catalog builder checks what landed in the library.
"""

import asyncio
import json
import os
import shutil
from pathlib import Path

import pytest
from kollabor_engine.mascots import build_catalog

from kollabor.apps.catalog import load_catalog, validate_catalog
from kollabor.apps.service import AppsService, install_mascot_package, read_mascot_package
from kollabor_agent import MCPManager

EXAMPLES = Path(__file__).resolve().parents[2] / "bundles" / "mascots" / "examples"


def _app(example: str, name: str) -> dict:
    return {
        "id": example,
        "kind": "mascot",
        "name": name,
        "description": f"{name} for tests.",
        "publisher": "Test",
        "homepage": "https://example.com/mascot",
        "official": True,
        "mascot": {"example": example},
    }


@pytest.fixture
def env(tmp_path):
    examples = tmp_path / "examples"
    for example in ("clay-walker", "puddle", "hamburger-hat"):
        shutil.copytree(EXAMPLES / example, examples / example)
    home = tmp_path / "home"
    home.mkdir()
    catalog = {
        "schema_version": 1,
        "updated": "2026-12-11",
        "recommended": [],
        "featured": [],
        "apps": [_app("clay-walker", "Clay Walker"), _app("puddle", "Puddle"), _app("hamburger-hat", "Hamburger Hat")],
    }
    service = AppsService(
        catalog=catalog,
        mcp_manager=MCPManager(mcp_dir=home / ".kollab" / "mcp"),
        home=home,
        workspace=tmp_path,
        which=lambda name: None,
        mascot_examples=examples,
    )
    return {"service": service, "library": home / ".kollab" / "mascots", "examples": examples}


def _row(service: AppsService, row_id: str) -> dict:
    return next(row for row in service.rows() if row["id"] == row_id)


def _files(library: Path) -> list[str]:
    return sorted(str(path.relative_to(library)) for path in library.rglob("*")) if library.exists() else []


def test_add_installs_the_package_where_the_engine_lists_it(env):
    service, library = env["service"], env["library"]
    assert _row(service, "mascot:clay-walker")["state"] == "available"

    result = asyncio.run(service.add("mascot:clay-walker"))

    assert result["ok"], result["message"]
    assert result["message"] == "Added Clay Walker. Pick it in Agent Settings, under Appearance."
    assert _files(library) == [
        "assets",
        "assets/local.clay-walker",
        "assets/local.clay-walker-headwear",
        "assets/local.clay-walker-headwear/headwear.glb",
        "assets/local.clay-walker/body.glb",
        "assets/local.clay-walker/poster.png",
        "characters",
        "characters/local.clay-walker.json",
        "parts",
        "parts/local.clay-walker-headwear.json",
    ]
    snapshot = build_catalog(library)
    assert snapshot.errors == ()
    assert [item["id"] for item in snapshot.items] == ["local.clay-walker", "local.clay-walker-headwear"]
    row = _row(service, "mascot:clay-walker")
    assert (row["state"], row["actions"], row["badges"]) == ("added", ["remove"], ["Mascot"])


def test_invalid_package_is_refused_by_file_and_field_and_leaves_nothing(env):
    service, library = env["service"], env["library"]
    manifest = env["examples"] / "puddle" / "local.puddle.json"
    broken = json.loads(manifest.read_text(encoding="utf-8"))
    broken["visual"]["activities"]["idle"]["frames"][0]["durationMs"] = 5
    manifest.write_text(json.dumps(broken), encoding="utf-8")

    result = asyncio.run(service.add("mascot:puddle"))

    assert not result["ok"]
    assert result["message"].startswith("Could not add Puddle: local.puddle.json: invalid_duration at ")
    assert "durationMs" in result["message"]
    assert _files(library) == []
    assert _row(service, "mascot:puddle")["state"] == "available"


def test_remove_takes_the_manifests_and_their_assets_out(env):
    service, library = env["service"], env["library"]
    assert asyncio.run(service.add("mascot:puddle"))["ok"]
    assert asyncio.run(service.add("mascot:hamburger-hat"))["ok"]

    result = asyncio.run(service.remove("mascot:puddle"))

    assert result == {"ok": True, "message": "Removed Puddle.", "mcp_changed": False, "skills_changed": False}
    assert _files(library) == ["assets", "characters", "parts", "parts/local.hamburger-hat.json"]
    assert [item["id"] for item in build_catalog(library).items] == ["local.hamburger-hat"]
    assert _row(service, "mascot:puddle")["state"] == "available"


def test_a_copy_with_other_bytes_is_the_users_own_and_stays(env):
    service, library = env["service"], env["library"]
    (library / "characters").mkdir(parents=True)
    own = library / "characters" / "local.puddle.json"
    own.write_text(json.dumps({"id": "local.puddle", "note": "mine"}), encoding="utf-8")

    row = _row(service, "mascot:puddle")

    assert (row["state"], row["actions"]) == ("added", [])
    assert row["note"] == "Your own copy is installed, so Apps leaves it alone"
    with pytest.raises(ValueError, match="can't be removed from Apps"):
        asyncio.run(service.remove("mascot:puddle"))
    assert own.exists()


def test_an_id_another_library_file_uses_is_refused(env):
    service, library = env["service"], env["library"]
    (library / "characters").mkdir(parents=True)
    (library / "characters" / "mine.json").write_text(json.dumps({"id": "local.puddle"}), encoding="utf-8")

    result = asyncio.run(service.add("mascot:puddle"))

    assert result == {
        "ok": False,
        "message": (
            "Could not add Puddle: characters/mine.json: duplicate_id at id (local.puddle is already in your library)"
        ),
        "mcp_changed": False,
        "skills_changed": False,
    }
    assert _files(library) == ["characters", "characters/mine.json"]


def test_bundled_catalog_lists_the_three_examples_under_mascots(tmp_path):
    catalog = load_catalog()
    assert validate_catalog(catalog) == []
    mascots = sorted(app["id"] for app in catalog["apps"] if app["kind"] == "mascot")
    assert mascots == ["clay-walker", "hamburger-hat", "puddle"]
    for example in mascots:
        assert (EXAMPLES / example).is_dir()
    service = AppsService(
        catalog=catalog,
        mcp_manager=MCPManager(mcp_dir=tmp_path / ".kollab" / "mcp"),
        home=tmp_path,
        workspace=tmp_path,
        which=lambda name: None,
    )
    assert {row["state"] for row in service.rows() if row["kind"] == "mascot"} == {"available"}
    sections = {section["id"]: section for section in service.sections(service.rows())}
    assert sections["mascot"]["title"] == "Mascots"
    assert sorted(sections["mascot"]["ids"]) == ["mascot:clay-walker", "mascot:hamburger-hat", "mascot:puddle"]


# Apps adds and removes only the files it ships; a person's other files and a failed step leave the library as it was.
needs_permissions = pytest.mark.skipif(
    os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), reason="needs POSIX folder permissions"
)


def test_add_keeps_files_it_does_not_ship_in_an_asset_folder(env):
    service, library = env["service"], env["library"]
    own = library / "assets" / "local.clay-walker-headwear" / "notes.txt"
    own.parent.mkdir(parents=True)
    own.write_text("mine", encoding="utf-8")

    result = asyncio.run(service.add("mascot:clay-walker"))

    assert result["ok"], result["message"]
    assert own.read_text(encoding="utf-8") == "mine"
    assert (own.parent / "headwear.glb").is_file()
    assert [item["id"] for item in build_catalog(library).items] == ["local.clay-walker", "local.clay-walker-headwear"]


def test_remove_keeps_files_it_did_not_ship(env):
    service, library = env["service"], env["library"]
    assert asyncio.run(service.add("mascot:puddle"))["ok"]
    own = library / "assets" / "local.puddle" / "notes.txt"
    own.write_text("mine", encoding="utf-8")

    result = asyncio.run(service.remove("mascot:puddle"))

    assert result["ok"], result["message"]
    assert own.read_text(encoding="utf-8") == "mine"
    assert not (library / "characters" / "local.puddle.json").exists()
    assert not (library / "assets" / "local.puddle" / "poster.png").exists()


@needs_permissions
def test_failed_add_leaves_the_library_as_it_was(env):
    service, library = env["service"], env["library"]
    part = library / "parts" / "local.clay-walker-headwear.json"
    part.parent.mkdir(parents=True)
    shutil.copyfile(env["examples"] / "clay-walker" / part.name, part)
    own = library / "assets" / "local.clay-walker-headwear" / "notes.txt"
    own.parent.mkdir(parents=True)
    own.write_text("mine", encoding="utf-8")
    characters = library / "characters"
    characters.mkdir()
    before = _files(library)
    characters.chmod(0o555)
    try:
        result = asyncio.run(service.add("mascot:clay-walker"))
    finally:
        characters.chmod(0o755)

    assert not result["ok"]
    assert _files(library) == before
    assert own.read_text(encoding="utf-8") == "mine"


@needs_permissions
def test_failed_remove_leaves_the_package_installed(env):
    service, library = env["service"], env["library"]
    assert asyncio.run(service.add("mascot:clay-walker"))["ok"]
    before = _files(library)
    characters = library / "characters"
    characters.chmod(0o555)
    try:
        result = asyncio.run(service.remove("mascot:clay-walker"))
    finally:
        characters.chmod(0o755)

    assert not result["ok"]
    assert _files(library) == before
    assert [item["id"] for item in build_catalog(library).items] == ["local.clay-walker", "local.clay-walker-headwear"]
    assert _row(service, "mascot:clay-walker")["state"] == "added"


def test_add_refuses_a_folder_where_a_package_file_goes(env):
    service, library = env["service"], env["library"]
    folder = library / "assets" / "local.puddle" / "poster.png"
    folder.mkdir(parents=True)
    (folder / "notes.txt").write_text("mine", encoding="utf-8")
    before = _files(library)

    result = asyncio.run(service.add("mascot:puddle"))

    assert not result["ok"]
    assert "assets/local.puddle/poster.png: not a safe file" in result["message"]
    assert _files(library) == before


@needs_permissions
def test_remove_does_not_follow_a_linked_asset_folder(env, tmp_path):
    service, library = env["service"], env["library"]
    assert asyncio.run(service.add("mascot:puddle"))["ok"]
    outside = tmp_path / "outside"
    (library / "assets" / "local.puddle").rename(outside)
    (library / "assets" / "local.puddle").symlink_to(outside, target_is_directory=True)
    kept = sorted(path.name for path in outside.iterdir())

    result = asyncio.run(service.remove("mascot:puddle"))

    assert not result["ok"]
    assert "not a safe directory" in result["message"]
    assert sorted(path.name for path in outside.iterdir()) == kept
    assert (library / "characters" / "local.puddle.json").is_file()


def test_install_leaves_a_same_named_manifest_that_holds_another_item(env):
    library = env["library"]
    draft = library / "characters" / "local.puddle.json"
    draft.parent.mkdir(parents=True)
    draft.write_text(json.dumps({"id": "local.mine", "kind": "character"}), encoding="utf-8")

    with pytest.raises(ValueError, match=r"characters/local\.puddle\.json: other_item at id"):
        install_mascot_package(read_mascot_package(env["examples"] / "puddle"), library)

    assert json.loads(draft.read_text(encoding="utf-8"))["id"] == "local.mine"
    assert _files(library) == ["characters", "characters/local.puddle.json"]


def test_first_add_keeps_a_file_the_person_put_where_a_package_file_goes(env):
    service, library = env["service"], env["library"]
    own = library / "assets" / "local.puddle" / "poster.png"
    own.parent.mkdir(parents=True)
    own.write_bytes(b"mine")
    before = _files(library)

    result = asyncio.run(service.add("mascot:puddle"))

    assert not result["ok"]
    assert "assets/local.puddle/poster.png: other_file" in result["message"]
    assert own.read_bytes() == b"mine"
    assert _files(library) == before


def test_reinstall_keeps_a_file_the_installed_manifest_does_not_name(env, tmp_path):
    library = env["library"]
    install_mascot_package(read_mascot_package(env["examples"] / "puddle"), library)
    own = library / "assets" / "local.puddle" / "alternate.png"
    own.write_bytes(b"mine")
    rebuilt = tmp_path / "rebuilt"
    shutil.copytree(env["examples"] / "puddle", rebuilt)
    manifest = json.loads((rebuilt / "local.puddle.json").read_text(encoding="utf-8"))
    manifest["poster"] = "alternate.png"
    (rebuilt / "local.puddle.json").write_text(json.dumps(manifest), encoding="utf-8")
    shutil.copyfile(rebuilt / "poster.png", rebuilt / "alternate.png")

    with pytest.raises(ValueError, match=r"assets/local\.puddle/alternate\.png: other_file"):
        install_mascot_package(read_mascot_package(rebuilt), library)

    assert own.read_bytes() == b"mine"
    installed = json.loads((library / "characters" / "local.puddle.json").read_text(encoding="utf-8"))
    assert installed["poster"] == "poster.png"


def test_a_reinstall_with_a_changed_asset_is_the_users_own_and_stays(env, tmp_path):
    """Review round 14: ownership covers every file Apps wrote, not only the manifests."""
    service, library = env["service"], env["library"]
    assert asyncio.run(service.add("mascot:puddle"))["ok"]
    mine = tmp_path / "my-puddle"
    shutil.copytree(env["examples"] / "puddle", mine)
    poster = (env["examples"] / "clay-walker" / "poster.png").read_bytes()
    assert poster != (mine / "poster.png").read_bytes()
    (mine / "poster.png").write_bytes(poster)
    install_mascot_package(read_mascot_package(mine), library)  # what `kollab --mascot install` runs

    row = _row(service, "mascot:puddle")

    assert (row["state"], row["actions"]) == ("added", [])
    assert row["note"] == "Your own copy is installed, so Apps leaves it alone"
    with pytest.raises(ValueError, match="can't be removed from Apps"):
        asyncio.run(service.remove("mascot:puddle"))
    assert (library / "assets" / "local.puddle" / "poster.png").read_bytes() == poster


def test_a_changed_asset_stays_when_another_package_file_was_taken_out(env):
    """Review round 15: a changed poster is the person's even after they took the package's hat out."""
    service, library = env["service"], env["library"]
    assert asyncio.run(service.add("mascot:clay-walker"))["ok"]
    poster = (env["examples"] / "puddle" / "poster.png").read_bytes()
    (library / "assets" / "local.clay-walker" / "poster.png").write_bytes(poster)
    (library / "parts" / "local.clay-walker-headwear.json").unlink()
    (library / "assets" / "local.clay-walker-headwear" / "headwear.glb").unlink()

    row = _row(service, "mascot:clay-walker")
    result = asyncio.run(service.add("mascot:clay-walker"))

    assert (row["state"], row["actions"]) == ("added", [])
    assert row["note"] == "Your own copy is installed, so Apps leaves it alone"
    assert not result["ok"]
    assert (library / "assets" / "local.clay-walker" / "poster.png").read_bytes() == poster


def test_a_mascot_with_a_missing_asset_can_be_added_back(env):
    """Review round 16: with its poster gone the engine hides Puddle, so Apps offers Add, which puts it back."""
    service, library = env["service"], env["library"]
    assert asyncio.run(service.add("mascot:puddle"))["ok"]
    (library / "assets" / "local.puddle" / "poster.png").unlink()

    row = _row(service, "mascot:puddle")
    result = asyncio.run(service.add("mascot:puddle"))

    assert (row["state"], row["actions"]) == ("available", ["add"])
    assert row["note"] == "Some of its files are missing, so Add puts them back"
    assert result["ok"], result["message"]
    assert [item["id"] for item in build_catalog(library).items if item.get("source") == "local"] == ["local.puddle"]
    assert _row(service, "mascot:puddle")["actions"] == ["remove"]


def test_a_package_file_left_behind_unchanged_is_taken_back(env):
    """Review round 18: with only the hat's manifest taken out, its unchanged model stays, and Add still repairs it."""
    service, library = env["service"], env["library"]
    assert asyncio.run(service.add("mascot:clay-walker"))["ok"]
    (library / "parts" / "local.clay-walker-headwear.json").unlink()

    row = _row(service, "mascot:clay-walker")
    result = asyncio.run(service.add("mascot:clay-walker"))

    assert (row["state"], row["actions"]) == ("available", ["add"])
    assert row["note"] == "Some of its files are missing, so Add puts them back"
    assert result["ok"], result["message"]
    local = sorted(item["id"] for item in build_catalog(library).items if item.get("source") == "local")
    assert local == ["local.clay-walker", "local.clay-walker-headwear"]
    assert _row(service, "mascot:clay-walker")["actions"] == ["remove"]


def test_a_changed_file_left_behind_is_the_users_own_and_stays(env):
    """Review round 18: a changed file where a taken-out manifest's model goes is the person's; no repair is offered."""
    service, library = env["service"], env["library"]
    assert asyncio.run(service.add("mascot:clay-walker"))["ok"]
    (library / "parts" / "local.clay-walker-headwear.json").unlink()
    model = library / "assets" / "local.clay-walker-headwear" / "headwear.glb"
    model.write_bytes(b"mine")

    row = _row(service, "mascot:clay-walker")
    result = asyncio.run(service.add("mascot:clay-walker"))

    assert (row["state"], row["actions"]) == ("added", [])
    assert row["note"] == "Your own copy is installed, so Apps leaves it alone"
    assert not result["ok"]
    assert model.read_bytes() == b"mine"


def test_a_package_installed_outside_apps_is_not_removed_from_apps(env):
    """Review round 19: the same files put in with kollab --mascot install are the person's; Apps offers no Remove."""
    service, library = env["service"], env["library"]
    install_mascot_package(read_mascot_package(env["examples"] / "puddle"), library)  # what --mascot install runs

    row = _row(service, "mascot:puddle")

    assert (row["state"], row["actions"]) == ("added", [])
    assert row["note"] == "Your own copy is installed, so Apps leaves it alone"
    with pytest.raises(ValueError, match="can't be removed from Apps"):
        asyncio.run(service.remove("mascot:puddle"))
    assert [item["id"] for item in build_catalog(library).items if item.get("source") == "local"] == ["local.puddle"]


def _ledger(env) -> Path:
    return env["library"].with_name("mascots-from-apps.json")


def test_add_puts_nothing_in_when_its_record_cannot_be_written(env):
    """Review round 20: the record is written before any file moves, so a failed write leaves the library as it was."""
    service, library = env["service"], env["library"]
    _ledger(env).mkdir(parents=True)

    result = asyncio.run(service.add("mascot:puddle"))

    assert not result["ok"]
    assert _files(library) == []


def test_remove_deletes_nothing_when_its_record_cannot_be_written(env):
    """Review round 20: Remove forgets the record first, so a failed write keeps every file."""
    service, library = env["service"], env["library"]
    assert asyncio.run(service.add("mascot:puddle"))["ok"]
    before = _files(library)
    _ledger(env).chmod(0o444)

    result = asyncio.run(service.remove("mascot:puddle"))

    assert not result["ok"]
    assert _files(library) == before


def test_a_reinstall_with_the_cli_after_apps_added_it_is_the_persons(env):
    """Review round 20: kollab --mascot install takes the package over, even with the bytes Apps wrote."""
    service, library = env["service"], env["library"]
    assert asyncio.run(service.add("mascot:puddle"))["ok"]
    install_mascot_package(read_mascot_package(env["examples"] / "puddle"), library)  # what --mascot install runs

    row = _row(service, "mascot:puddle")

    assert (row["state"], row["actions"]) == ("added", [])
    assert row["note"] == "Your own copy is installed, so Apps leaves it alone"


def test_apps_does_not_repair_a_copy_put_in_another_way(env):
    """Review round 20: a repair would make Apps the owner, and Remove would then delete the person's manifest."""
    service, library = env["service"], env["library"]
    install_mascot_package(read_mascot_package(env["examples"] / "puddle"), library)  # what --mascot install runs
    (library / "assets" / "local.puddle" / "poster.png").unlink()

    row = _row(service, "mascot:puddle")
    result = asyncio.run(service.add("mascot:puddle"))

    assert (row["state"], row["actions"]) == ("added", [])
    assert row["note"] == "Your own copy is installed, so Apps leaves it alone"
    assert not result["ok"]
    assert (library / "characters" / "local.puddle.json").exists()


def test_a_manifest_put_back_by_hand_is_the_persons(env):
    """Review round 21: Apps owns the exact files it placed; a manifest copied back by hand, even unchanged, is not."""
    service, library = env["service"], env["library"]
    assert asyncio.run(service.add("mascot:puddle"))["ok"]
    manifest = library / "characters" / "local.puddle.json"
    data = manifest.read_bytes()
    manifest.unlink()
    manifest.write_bytes(data)

    row = _row(service, "mascot:puddle")

    assert (row["state"], row["actions"]) == ("added", [])
    assert row["note"] == "Your own copy is installed, so Apps leaves it alone"
    with pytest.raises(ValueError, match="can't be removed from Apps"):
        asyncio.run(service.remove("mascot:puddle"))
    assert manifest.read_bytes() == data


def test_an_asset_put_back_by_hand_is_the_persons(env):
    """Review round 21: the same holds for a model or poster file copied back by hand."""
    service, library = env["service"], env["library"]
    assert asyncio.run(service.add("mascot:puddle"))["ok"]
    poster = library / "assets" / "local.puddle" / "poster.png"
    data = poster.read_bytes()
    poster.unlink()
    poster.write_bytes(data)

    row = _row(service, "mascot:puddle")

    assert (row["state"], row["actions"]) == ("added", [])
    assert row["note"] == "Your own copy is installed, so Apps leaves it alone"


def test_apps_add_keeps_a_file_put_back_by_hand_after_its_manifest_went(env):
    """Review round 22: with no manifest left, Add still must not take over a poster the person copied back by hand."""
    service, library = env["service"], env["library"]
    assert asyncio.run(service.add("mascot:puddle"))["ok"]
    (library / "characters" / "local.puddle.json").unlink()
    poster = library / "assets" / "local.puddle" / "poster.png"
    data = poster.read_bytes()
    poster.unlink()
    poster.write_bytes(data)
    theirs = os.stat(poster).st_ino

    result = asyncio.run(service.add("mascot:puddle"))

    assert not result["ok"]
    assert "assets/local.puddle/poster.png: other_file" in result["message"]
    assert os.stat(poster).st_ino == theirs
    assert not (library / "characters" / "local.puddle.json").exists()
