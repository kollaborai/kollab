"""File routes respect the symlink setting for in-workspace links (#3917)."""

import asyncio

import pytest

from kollabor.code_service.files import read_file, resolve_names, write_file
from kollabor.code_service.settings import CodeSettings


@pytest.mark.parametrize("name", ["alias.txt", "linked/target.txt", "linked/new.txt", "dangling.txt"])
def test_file_routes_refuse_internal_symlinks_by_default(tmp_path, name):
    folder = tmp_path / "folder"
    folder.mkdir()
    target = folder / "target.txt"
    target.write_text("secret")
    (tmp_path / "alias.txt").symlink_to(target)
    (tmp_path / "linked").symlink_to(folder, target_is_directory=True)
    (tmp_path / "dangling.txt").symlink_to(folder / "missing.txt")

    read = read_file(str(tmp_path), {"path": name})
    write = asyncio.run(write_file(str(tmp_path), {"path": name, "content": "changed"}))

    assert read.status_code == 403
    assert write.status_code == 403
    assert target.read_text() == "secret"
    assert not (folder / "new.txt").exists()
    assert not (folder / "missing.txt").exists()


def test_follow_enabled_and_regular_paths_still_work(tmp_path):
    target = tmp_path / "target.txt"
    target.write_text("secret")
    (tmp_path / "alias.txt").symlink_to(target)
    cfg = CodeSettings(follow_symlinks=True)

    assert read_file(str(tmp_path), {"path": "alias.txt"}, cfg).content["data"]["content"] == "secret"
    assert asyncio.run(write_file(str(tmp_path), {"path": "alias.txt", "content": "changed"}, cfg)).status_code == 200
    assert target.read_text() == "changed"
    assert read_file(str(tmp_path), {"path": "target.txt"}).status_code == 200
    assert asyncio.run(write_file(str(tmp_path), {"path": "new.txt", "content": "new"})).status_code == 200


def test_resolve_does_not_offer_internal_symlinks_when_disabled(tmp_path):
    target = tmp_path / "target.txt"
    target.write_text("secret")
    (tmp_path / "alias.txt").symlink_to(target)

    assert resolve_names(str(tmp_path), {"names": ["alias.txt"]}).content["data"]["files"] == {}
    enabled = resolve_names(str(tmp_path), {"names": ["alias.txt"]}, CodeSettings(follow_symlinks=True))
    assert enabled.content["data"]["files"] == {"alias.txt": str(tmp_path / "alias.txt")}
