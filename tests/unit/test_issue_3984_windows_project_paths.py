"""On Windows, two projects whose paths get the same folder name each have their own state (#3984)."""

import os
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from kollabor_config import config_utils as paths
from kollabor_config import hub_paths


@pytest.fixture
def work(tmp_path, monkeypatch):
    """The config root and two projects, `a_b` and `a/b`, that share the old folder name."""
    monkeypatch.setattr(paths, "_legacy_encode_project_path", lambda _: "drive-relative name of an older version")
    first, second = tmp_path / "work" / "a_b", tmp_path / "work" / "a" / "b"
    first.mkdir(parents=True)
    second.mkdir(parents=True)
    assert paths.encode_project_path(first) == paths.encode_project_path(second)
    return tmp_path / "config", first, second


def state(project, root, **options):
    return paths._windows_project_state_dir(project, root, **options)


def test_both_projects_start_and_keep_their_own_state(work):
    root, first, second = work
    one, two = state(first, root), state(second, root)
    assert one != two
    (one / "config.json").write_text("first", encoding="utf-8")
    (two / "config.json").write_text("second", encoding="utf-8")

    for _ in range(2):  # every later start finds the same folders
        assert (state(second, root), state(first, root)) == (two, one)
    assert [(folder / "config.json").read_text(encoding="utf-8") for folder in (one, two)] == ["first", "second"]
    assert paths._read_project_owner(one) == paths._project_owner(first, None)
    assert paths._read_project_owner(two) == paths._project_owner(second, None)


def test_a_project_without_a_collision_keeps_the_readable_name(work):
    root, first, _ = work
    assert state(first, root).name == paths.encode_project_path(first)


def test_the_second_project_keeps_its_state_when_the_first_ones_is_gone(work):
    root, first, second = work
    one, two = state(first, root), state(second, root)
    (two / "config.json").write_text("second", encoding="utf-8")
    (one / paths._PROJECT_OWNER_FILE).unlink()
    one.rmdir()
    assert state(second, root) == two


def test_looking_it_up_creates_nothing(work):
    root, first, second = work
    one = state(first, root)
    expected = state(second, root, create_new=False)
    assert not expected.exists()
    assert list((root / "projects").iterdir()) == [one]
    assert state(second, root) == expected.resolve()
    assert state(second, root, create_new=False) == expected.resolve()


def test_an_older_folder_of_unknown_owner_still_stops_the_start(work):
    root, first, second = work
    shared = root / "projects" / paths.encode_project_path(first)
    shared.mkdir(parents=True)
    for project in (first, second):
        with pytest.raises(paths.ProjectStateLocationError, match="Cannot establish ownership"):
            state(project, root, create_new=False)
    assert list((root / "projects").iterdir()) == [shared]


def test_something_else_in_the_place_of_its_own_folder_is_not_used(work):
    root, first, second = work
    state(first, root)
    place = state(second, root, create_new=False)
    place.write_text("not a folder", encoding="utf-8")
    with pytest.raises(paths.ProjectStateLocationError, match="not a regular directory"):
        state(second, root)
    assert place.read_text(encoding="utf-8") == "not a folder"


def test_an_unowned_own_folder_still_stops_the_start(work, monkeypatch):
    monkeypatch.setattr(paths, "_PROJECT_OWNER_WAIT_SECONDS", 0)
    root, _, second = work
    own = root / "projects" / paths._own_project_state_name(second)
    own.mkdir(parents=True)
    (own / "saved-data").write_text("keep", encoding="utf-8")

    with pytest.raises(paths.ProjectStateLocationError, match="Cannot establish ownership"):
        state(second, root)
    assert (own / "saved-data").read_text(encoding="utf-8") == "keep"


def test_a_start_waits_for_the_owner_file_of_a_start_just_before_it(work, monkeypatch):
    root, _, second = work
    own = root / "projects" / paths._own_project_state_name(second)
    own.mkdir(parents=True)  # the other start has made the folder and writes its owner file next

    def other_start(_seconds):
        paths._write_project_owner(own, paths._project_owner(second, None))

    monkeypatch.setattr(paths, "time", SimpleNamespace(monotonic=time.monotonic, sleep=other_start))
    assert state(second, root) == own.resolve()


def test_both_started_at_once_get_different_folders(work):
    root, first, second = work
    with ThreadPoolExecutor(max_workers=8) as pool:
        found = list(pool.map(lambda project: state(project, root), [first, second] * 4))
    assert len(set(found[0::2])) == len(set(found[1::2])) == 1
    assert found[0] != found[1]


def test_their_agents_do_not_share_a_hub(work, monkeypatch):
    _, first, second = work
    monkeypatch.setattr(hub_paths, "os", SimpleNamespace(name="nt", fsencode=os.fsencode, path=os.path))
    assert hub_paths.hub_project_socket_key(first) != hub_paths.hub_project_socket_key(second)
