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
from kollabor.apps.service import AppsService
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
        "message": "Could not add Puddle: another package in your library already uses local.puddle",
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
