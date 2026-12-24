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


def test_explicit_selection_claims_only_the_chosen_project(tmp_path, monkeypatch):
    root = tmp_path / "config"
    first = tmp_path / "a_b" / "c"
    other = tmp_path / "a" / "b_c"
    old = root / "projects" / paths._legacy_encode_project_path(first)
    old.mkdir(parents=True, mode=0o700)
    (old / "saved").write_text("private", encoding="utf-8")
    monkeypatch.setenv("KOLLAB_PROJECT_DATA_PROJECT", str(first))
    monkeypatch.setenv("KOLLAB_PROJECT_DATA_DIR", str(old))
    assert paths._posix_project_state_dir(first, root) == old.resolve()
    assert paths._read_project_owner(old) == paths._project_owner(first, None)
    monkeypatch.setenv("KOLLAB_PROJECT_DATA_PROJECT", str(other))
    with pytest.raises(paths.ProjectStateLocationError, match="belongs to another project"):
        paths._posix_project_state_dir(other, root)
    monkeypatch.delenv("KOLLAB_PROJECT_DATA_DIR")
    monkeypatch.delenv("KOLLAB_PROJECT_DATA_PROJECT")
    assert paths._posix_project_state_dir(other, root) != old
    assert (old / "saved").read_text(encoding="utf-8") == "private"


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


def test_config_explicit_selection_claims_only_current_project(tmp_path, monkeypatch):
    from kollabor_config.loader import _project_config_dirs

    root = tmp_path / "config"
    project = tmp_path / "project"
    project.mkdir()
    legacy = root / "projects" / paths._legacy_encode_project_path(project)
    legacy.mkdir(parents=True, mode=0o700)
    monkeypatch.setattr(paths, "get_config_directory_candidates", lambda: [root])
    monkeypatch.setenv("KOLLAB_PROJECT_DATA_PROJECT", str(project))
    monkeypatch.setenv("KOLLAB_PROJECT_DATA_DIR", str(legacy))
    monkeypatch.chdir(tmp_path)
    with pytest.raises(paths.ProjectStateLocationError, match="no ownership claim"):
        _project_config_dirs(project)
    assert paths._read_project_owner(legacy) is None
    monkeypatch.chdir(project)
    assert _project_config_dirs() == [legacy.resolve()]
    assert paths._read_project_owner(legacy) == paths._project_owner(project, None)
    monkeypatch.delenv("KOLLAB_PROJECT_DATA_PROJECT")
    monkeypatch.delenv("KOLLAB_PROJECT_DATA_DIR")
    assert _project_config_dirs() == [legacy.resolve()]


def test_unmarked_and_claimed_locations_both_stop_without_selection(tmp_path):
    root = tmp_path / "config"
    project = tmp_path / "work"
    new = paths._posix_project_state_dir(project, root)
    old = root / "projects" / paths._legacy_encode_project_path(project)
    old.mkdir(parents=True)
    with pytest.raises(paths.ProjectStateLocationError, match="Multiple project state"):
        paths._posix_project_state_dir(project, root)
    assert new.exists() and old.exists()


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


def test_selection_rejects_nonprivate_and_read_only_unclaimed(tmp_path, monkeypatch):
    project = tmp_path / "work"
    selected = tmp_path / "old"
    selected.mkdir(mode=0o700)
    monkeypatch.setenv("KOLLAB_PROJECT_DATA_PROJECT", str(project))
    monkeypatch.setenv("KOLLAB_PROJECT_DATA_DIR", str(selected))
    with pytest.raises(paths.ProjectStateLocationError, match="no ownership claim"):
        paths._posix_project_state_dir(project, tmp_path / "root", create_new=False)
    assert list(selected.iterdir()) == []
    selected.chmod(0o755)
    with pytest.raises(paths.ProjectStateLocationError, match="not a private directory"):
        paths._posix_project_state_dir(project, tmp_path / "root")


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


def test_selected_symlink_is_not_followed(tmp_path, monkeypatch):
    project = tmp_path / "work"
    target = tmp_path / "target"
    target.mkdir(mode=0o700)
    link = tmp_path / "link"
    link.symlink_to(target, target_is_directory=True)
    monkeypatch.setenv("KOLLAB_PROJECT_DATA_PROJECT", str(project))
    monkeypatch.setenv("KOLLAB_PROJECT_DATA_DIR", str(link))
    with pytest.raises(paths.ProjectStateLocationError, match="not a private directory"):
        paths._posix_project_state_dir(project, tmp_path / "root")
    assert list(target.iterdir()) == []


def test_normal_project_recovers_existing_sessions_after_selection(tmp_path, monkeypatch):
    root = tmp_path / "config"
    project = tmp_path / "normal" / "project"
    old = root / "projects" / paths._legacy_encode_project_path(project)
    sessions = old / "conversations"
    sessions.mkdir(parents=True, mode=0o700)
    old.chmod(0o700)
    saved = sessions / "session_existing.jsonl"
    original = b'{"type":"conversation_metadata","cwd":"/earlier/workspace"}\n'
    saved.write_bytes(original)
    with pytest.raises(paths.ProjectStateLocationError, match="Cannot establish ownership"):
        paths._posix_project_state_dir(project, root)
    monkeypatch.setenv("KOLLAB_PROJECT_DATA_PROJECT", str(project))
    monkeypatch.setenv("KOLLAB_PROJECT_DATA_DIR", str(old))
    assert (paths._posix_project_state_dir(project, root) / "conversations" / saved.name).read_bytes() == original
    monkeypatch.delenv("KOLLAB_PROJECT_DATA_PROJECT")
    monkeypatch.delenv("KOLLAB_PROJECT_DATA_DIR")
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
