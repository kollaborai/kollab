"""POSIX project state identity and legacy ownership regression coverage."""
import pytest

from kollabor_config import config_utils as paths

pytestmark = pytest.mark.skipif(paths.IS_WINDOWS, reason="POSIX project paths")


def test_colliding_legacy_names_use_distinct_state(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "get_config_directory_candidates", lambda: [tmp_path / "home"])
    a = tmp_path / "a_b" / "c"
    b = tmp_path / "a" / "b_c"
    assert paths.get_project_data_dir(a) != paths.get_project_data_dir(b)


@pytest.mark.parametrize("parts", [("plain", "project"), ("a_b", "c")])
def test_existing_legacy_state_is_claimed_in_place(tmp_path, monkeypatch, parts):
    root = tmp_path / "home"
    monkeypatch.setattr(paths, "get_config_directory_candidates", lambda: [root])
    project = tmp_path.joinpath(*parts)
    legacy = root / "projects" / paths._legacy_encode_project_path(project)
    legacy.mkdir(parents=True, mode=0o700)
    (legacy / "private.txt").write_text("preserve", encoding="utf-8")
    assert paths.get_project_data_dir(project) == legacy.resolve()
    assert paths._read_project_owner(legacy) == paths._project_owner(project, None)
    assert (legacy / "private.txt").read_text(encoding="utf-8") == "preserve"


def test_read_only_lookup_finds_unclaimed_legacy_state_without_writing(tmp_path):
    root = tmp_path / "config"
    project = tmp_path / "plain" / "project"
    legacy = root / "projects" / paths._legacy_encode_project_path(project)
    legacy.mkdir(parents=True, mode=0o700)
    (legacy / "private.txt").write_text("preserve", encoding="utf-8")
    assert paths._posix_project_state_dir(project, root, create_new=False) == legacy.resolve()
    assert paths._read_project_owner(legacy) is None
    assert (legacy / "private.txt").read_text(encoding="utf-8") == "preserve"


def _old_folder(root, project, mode=0o755):
    folder = root / "projects" / paths._legacy_encode_project_path(project)
    folder.mkdir(parents=True)
    folder.chmod(mode)
    (folder / "saved").write_text("keep", encoding="utf-8")
    return folder.resolve()


def test_a_folder_an_older_version_makes_later_does_not_stop_the_project(tmp_path):
    root, project = tmp_path / "config", tmp_path / "work"
    own = paths._posix_project_state_dir(project, root)
    old = _old_folder(root, project)
    assert paths._posix_project_state_dir(project, root) == own
    assert paths._read_project_owner(old) is None


def test_a_start_that_ended_before_the_owner_mark_does_not_stop_the_next_one(tmp_path):
    root, project = tmp_path / "config", tmp_path / "work"
    own = root / "projects" / paths._posix_project_state_name(project)
    own.mkdir(parents=True)
    assert paths._posix_project_state_dir(project, root) == own.resolve()
    assert paths._posix_project_state_dir(project, root, create_new=False) == own.resolve()


def test_colliding_projects_that_start_together_share_nothing(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    a, b = tmp_path / "a_b" / "c", tmp_path / "a" / "b_c"
    for turn in range(20):
        root, barrier = tmp_path / f"config{turn}", Barrier(6)
        old = _old_folder(root, a)

        def start(project, root=root, barrier=barrier):
            barrier.wait(timeout=5)
            return paths._posix_project_state_dir(project, root)

        with ThreadPoolExecutor(max_workers=6) as pool:
            got = list(pool.map(start, [a, b] * 3))
        assert len(set(got[::2])) == len(set(got[1::2])) == 1
        assert got[0] != got[1] and old in got[:2]
        assert (old / "saved").read_text(encoding="utf-8") == "keep"


def test_a_marked_folder_is_never_used_by_another_project(tmp_path):
    root, first, other = tmp_path / "config", tmp_path / "a_b" / "c", tmp_path / "a" / "b_c"
    old = _old_folder(root, first)
    assert paths._posix_project_state_dir(first, root) == old
    for create in (False, True, False):
        assert paths._posix_project_state_dir(other, root, create_new=create) != old


def test_a_folder_that_cannot_be_marked_still_starts(tmp_path, monkeypatch):
    root, project = tmp_path / "config", tmp_path / "work"
    old = _old_folder(root, project)

    def no_links(*_args):
        raise OSError("hard links are not supported")

    monkeypatch.setattr(paths.os, "link", no_links)
    state = paths._posix_project_state_dir(project, root)
    own = root / "projects" / paths._posix_project_state_name(project)
    assert state == own.resolve()
    assert (old / "saved").read_text(encoding="utf-8") == "keep"
    assert paths._posix_project_state_dir(tmp_path / "new", root).is_dir()


def test_unmarkable_colliding_legacy_projects_use_distinct_state(tmp_path, monkeypatch):
    root = tmp_path / "config"
    first, second = tmp_path / "a_b" / "c", tmp_path / "a" / "b_c"
    old = _old_folder(root, first)

    def no_links(*_args):
        raise OSError("hard links are not supported")

    monkeypatch.setattr(paths.os, "link", no_links)
    first_state = paths._posix_project_state_dir(first, root)
    second_state = paths._posix_project_state_dir(second, root)

    assert first_state != second_state
    assert first_state != old and second_state != old
    assert (old / "saved").read_text(encoding="utf-8") == "keep"


def test_a_symlink_is_refused_without_asking_for_a_command(tmp_path):
    root, project, target = tmp_path / "config", tmp_path / "work", tmp_path / "target"
    target.mkdir()
    link = root / "projects" / paths._legacy_encode_project_path(project)
    link.parent.mkdir(parents=True)
    link.symlink_to(target, target_is_directory=True)
    with pytest.raises(paths.ProjectStateLocationError, match="not a regular directory") as caught:
        paths._posix_project_state_dir(project, root)
    assert "KOLLAB_" not in str(caught.value)
    assert list(target.iterdir()) == []


def test_read_only_probe_does_not_create_state(tmp_path):
    root = tmp_path / "config"
    result = paths._posix_project_state_dir(tmp_path / "work", root, create_new=False)
    assert result.name.startswith("project-")
    assert not root.exists()


def test_config_lookup_does_not_create_project_state(tmp_path, monkeypatch):
    from kollabor_config.loader import _project_config_dirs

    root = tmp_path / "config"
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.chdir(project)
    monkeypatch.setattr(paths, "get_config_directory_candidates", lambda: [root])
    assert _project_config_dirs() == [root / "projects" / paths._posix_project_state_name(project)]
    assert not root.exists()


def test_shared_hub_socket_keys_do_not_use_lossy_slug(tmp_path):
    import hashlib

    from kollabor_config.hub_paths import hub_project_socket_key

    first, second = tmp_path / "a_b" / "c", tmp_path / "a" / "b_c"
    def old_key(project):
        return hashlib.sha256(paths.encode_project_path(project).encode()).hexdigest()[:12]

    assert old_key(first) == old_key(second)
    assert hub_project_socket_key(first) != hub_project_socket_key(second)
    assert hub_project_socket_key(first) != old_key(first)
    assert hub_project_socket_key(second) != old_key(second)


def test_cleanup_keeps_identity_addressed_state(tmp_path):
    from kollabor_config.projects_sweep import build_sweep_plan

    root = tmp_path / "config"
    state = paths._posix_project_state_dir(tmp_path / "gone", root)
    (state / "saved").write_text("private", encoding="utf-8")
    plan = build_sweep_plan(root / "projects", active_window_hours=0)
    assert not plan.quarantines and not plan.empty_shells
    assert state.exists()


def test_concurrent_starts_share_one_verified_owner(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    project = tmp_path / "workspace"
    root = tmp_path / "config"
    barrier = Barrier(4)

    def start():
        barrier.wait(timeout=5)
        return paths._posix_project_state_dir(project, root)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: start(), range(4)))
    assert len(set(results)) == 1
    assert paths._read_project_owner(results[0]) == paths._project_owner(project, None)


def test_an_existing_project_finds_its_saved_sessions(tmp_path):
    root = tmp_path / "config"
    project = tmp_path / "normal" / "project"
    old = root / "projects" / paths._legacy_encode_project_path(project)
    sessions = old / "conversations"
    sessions.mkdir(parents=True, mode=0o700)
    old.chmod(0o700)
    saved = sessions / "session_existing.jsonl"
    original = b'{"type":"conversation_metadata","cwd":"/earlier/workspace"}\n'
    saved.write_bytes(original)
    assert paths._posix_project_state_dir(project, root) == old.resolve()
    assert paths._read_project_owner(old) == paths._project_owner(project, None)
    assert (paths._posix_project_state_dir(project, root) / "conversations" / saved.name).read_bytes() == original


def test_legacy_presence_rejects_other_projects_and_missing_identity(tmp_path, monkeypatch):
    import json

    from plugins.hub import presence, project_scope

    current = tmp_path / "a_b" / "c"
    other = tmp_path / "a" / "b_c"
    primary, legacy = tmp_path / "current", tmp_path / "legacy"
    primary.mkdir()
    legacy.mkdir()
    (legacy / "own.json").write_text(json.dumps({"project": str(current)}))
    (legacy / "other.json").write_text(json.dumps({"project": str(other)}))
    (legacy / "unknown.json").write_text("{}")
    monkeypatch.setattr(presence, "_legacy_presence_dir", lambda: legacy)
    monkeypatch.setattr(project_scope, "is_project_scoped", lambda: True)
    monkeypatch.setattr(project_scope, "resolve_project_root", lambda: current.resolve())
    assert [path.name for path in presence._presence_files(primary)] == ["own.json"]
