"""Issue #3311: a folder name may contain two dots; names that are not one plain component stay refused."""

import asyncio
import os

import pytest

from kollabor.code_service.files import make_folder


def _make_folder(workspace, name):
    return asyncio.run(make_folder(str(workspace), {"parent": ".", "name": name}))


def test_name_with_two_dots_inside_is_created(tmp_path):
    reply = _make_folder(tmp_path, "release..backup")

    assert reply.status_code == 200
    assert os.path.isdir(tmp_path / "release..backup")


@pytest.mark.parametrize("name", ["..", ".", ".. ", "...", "a/b", "a\\b", "a\0b"])
def test_names_that_are_not_one_plain_component_are_refused(tmp_path, name):
    reply = _make_folder(tmp_path, name)

    assert reply.status_code == 400
    assert reply.content["error"]["code"] == "invalid_name"
    assert os.listdir(tmp_path) == []
