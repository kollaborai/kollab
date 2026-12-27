"""fs.resolve: which of the names an agent wrote are files the Code Editor can open (#3304)."""

import asyncio

import pytest

from kollabor import code_service
from kollabor.code_service.settings import CodeSettings


@pytest.fixture
def ws(tmp_path):
    root = tmp_path.resolve() / "ws"
    root.mkdir()
    return root


def _write(path, data=b"x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return str(path)


def _call(root, names, **settings):
    cfg = CodeSettings(**settings)
    return asyncio.run(code_service.call("fs.resolve", {"names": names}, root=str(root), settings=cfg))


def _files(root, *names, **settings):
    answer = _call(root, list(names), **settings)
    assert answer["status"] == 200, answer
    assert answer["body"]["data"]["root"] == str(root)
    return answer["body"]["data"]["files"]


def test_relative_and_absolute_names_of_real_files_resolve(ws):
    plan = _write(ws / "launch" / "plan.md")

    assert _files(ws, "launch/plan.md", "./launch/plan.md", plan) == {
        "launch/plan.md": plan,
        "./launch/plan.md": plan,
        plan: plan,
    }


def test_a_home_path_inside_the_folder_resolves(ws, monkeypatch):
    monkeypatch.setenv("HOME", str(ws.parent))
    monkeypatch.setenv("USERPROFILE", str(ws.parent))
    plan = _write(ws / "plan.md")

    assert _files(ws, "~/ws/plan.md") == {"~/ws/plan.md": plan}


def test_what_the_editor_cannot_open_is_left_out(ws):
    (ws / "docs").mkdir()
    _write(ws / "logo.png")
    _write(ws / "big.txt", b"x" * (17 * 1024))
    _write(ws / ".git" / "config")
    outside = _write(ws.parent / "secret.txt")

    names = ("missing.md", "docs", "logo.png", "big.txt", ".git/config", outside, "../secret.txt", "/", ".", "a\0b")

    assert _files(ws, *names, max_file_kb=16) == {}


def test_a_link_that_leaves_the_folder_is_left_out(ws):
    outside = ws.parent / "outside.txt"
    _write(outside)
    try:
        (ws / "peek.txt").symlink_to(outside)
    except OSError:
        pytest.skip("this system cannot make symlinks")

    assert _files(ws, "peek.txt") == {}


def test_a_short_name_resolves_when_exactly_one_file_ends_with_it(ws):
    only = _write(ws / "src" / "app" / "main.ts")
    _write(ws / "a" / "index.ts")
    _write(ws / "b" / "index.ts")
    _write(ws / "src" / "domain.ts")

    assert _files(ws, "main.ts", "app/main.ts", "index.ts", "b/index.ts") == {
        "main.ts": only,
        "app/main.ts": only,
        "b/index.ts": str(ws / "b" / "index.ts"),
    }


def test_the_exact_path_wins_over_other_files_with_the_same_name(ws):
    top = _write(ws / "README.md")
    _write(ws / "docs" / "README.md")

    assert _files(ws, "README.md") == {"README.md": top}


def test_a_short_name_is_not_guessed_when_the_folder_is_too_large_to_search(ws):
    for number in range(101):
        _write(ws / "many" / f"f{number}.txt")
    exact = _write(ws / "z" / "main.ts")

    assert _files(ws, "main.ts", "z/main.ts", search_max_files=100) == {"z/main.ts": exact}


def test_the_home_folder_is_never_searched_for_a_short_name(ws, monkeypatch):
    monkeypatch.setenv("HOME", str(ws))
    monkeypatch.setenv("USERPROFILE", str(ws))
    exact = _write(ws / "src" / "main.ts")

    assert _files(ws, "main.ts", "src/main.ts") == {"src/main.ts": exact}


@pytest.mark.parametrize("names", [None, "plan.md", [1], [""], ["x" * 1025], ["x"] * 201])
def test_a_request_that_is_not_a_short_list_of_names_is_refused(ws, names):
    answer = _call(ws, names)

    assert answer["status"] == 400
    assert answer["body"]["error"]["code"] == "invalid_names"


def test_read_only_still_answers(ws):
    plan = _write(ws / "plan.md")

    assert _files(ws, "plan.md", read_only=True) == {"plan.md": plan}
