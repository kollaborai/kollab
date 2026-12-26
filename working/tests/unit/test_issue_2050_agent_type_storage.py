"""Storage contract for named agent types (#2050)."""

from __future__ import annotations

import multiprocessing
import os
from pathlib import Path

import pytest


@pytest.fixture
def store(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    from kollabor_agent.agent_types import AgentTypeStore

    return AgentTypeStore()


def payload(name: str = "Research") -> dict:
    return {
        "name": name,
        "description": "A research type",
        "section_order": ["role"],
        "enabled_sections": ["role"],
        "tools": ["future-tool"],
        "skills": ["future-skill"],
        "sections": [{"id": "role", "title": "Role", "text": "Body", "provider_variants": []}],
    }


def test_create_and_save_publish_immutable_versions(store):
    created = store.create(**payload())
    assert created["version"] == 1
    folder = store.root / created["slug"]
    assert (folder / "current").read_text() == "1\n"
    assert (folder / "versions/1/type.json").is_file()
    changed = payload()
    changed["sections"][0]["text"] = "Changed"
    saved = store.save(created["slug"], {**changed, "base_version": 1})
    assert saved["version"] == 2
    assert (folder / "current").read_text() == "2\n"
    assert store.get(created["slug"])["sections"][0]["text"] == "Changed"


def test_reader_resolves_current_once_during_save(store, monkeypatch):
    created = store.create(**payload())
    resolved = store.resolve_current(created["slug"])
    changed = payload()
    changed["sections"][0]["text"] = "New body"
    store.save(created["slug"], {**changed, "base_version": 1})
    assert store.read_version(created["slug"], resolved)["sections"][0]["text"] == "Body"
    assert store.get(created["slug"])["sections"][0]["text"] == "New body"


def test_prunes_after_publish_and_keeps_latest_twenty(store):
    item = store.create(**payload())
    for version in range(1, 22):
        data = payload()
        data["sections"][0]["text"] = str(version)
        item = store.save(item["slug"], {**data, "base_version": version})
    versions = sorted(int(path.name) for path in (store.root / item["slug"] / "versions").iterdir())
    assert versions == list(range(3, 23))


def test_failed_publish_keeps_old_current_readable(store, monkeypatch):
    item = store.create(**payload())
    import kollabor_agent.agent_types as module

    real_replace = module.os.replace

    def fail_current(src, dst):
        if Path(dst).name == "current":
            raise OSError("publish failed")
        return real_replace(src, dst)

    monkeypatch.setattr(module.os, "replace", fail_current)
    changed = payload()
    changed["sections"][0]["text"] = "Not published"
    with pytest.raises(OSError):
        store.save(item["slug"], {**changed, "base_version": 1})
    assert store.get(item["slug"])["version"] == 1
    assert store.get(item["slug"])["sections"][0]["text"] == "Body"


def test_unpublished_snapshot_is_hidden_and_replaced_by_next_save(store):
    item = store.create(**payload())
    folder = store.root / item["slug"]
    changed = payload()
    changed["sections"][0]["text"] = "Published after recovery"
    store._write_snapshot(folder, 2, changed)

    assert [version["version"] for version in store.versions(item["slug"])] == [1]
    saved = store.save(item["slug"], {**changed, "base_version": 1})

    assert saved["version"] == 2
    assert saved["sections"][0]["text"] == "Published after recovery"
    assert [version["version"] for version in store.versions(item["slug"])] == [2, 1]


@pytest.mark.parametrize("field,value", [("slug", "../x"), ("section id", "Bad_ID"), ("provider", "open ai")])
def test_slug_section_and_provider_patterns_are_enforced(store, field, value):
    data = payload()
    if field == "slug":
        with pytest.raises(ValueError):
            store.get(value)
    elif field == "section id":
        data["section_order"] = [value]
        data["enabled_sections"] = [value]
        data["sections"][0]["id"] = value
        with pytest.raises(ValueError):
            store.create(**data)
    else:
        data["sections"][0]["provider_variants"] = [{"provider": value, "text": "x"}]
        with pytest.raises(ValueError):
            store.create(**data)


def test_limits_and_invalid_section_references_rejected(store):
    data = payload()
    data["sections"] = [{"id": f"s-{n}", "title": "T", "text": "", "provider_variants": []} for n in range(101)]
    data["section_order"] = [section["id"] for section in data["sections"]]
    data["enabled_sections"] = []
    with pytest.raises(ValueError):
        store.create(**data)
    data = payload()
    data["sections"][0]["text"] = "é" * 32769
    with pytest.raises(ValueError):
        store.create(**data)
    for mutate in (
        lambda item: item["sections"].append(item["sections"][0]),
        lambda item: item.update(section_order=[]),
        lambda item: item.update(enabled_sections=["missing"]),
        lambda item: item.update(tools="tool"),
        lambda item: item.update(skills=["ok", 2]),
    ):
        item = payload()
        mutate(item)
        with pytest.raises(ValueError):
            store.create(**item)


def test_frontmatter_is_strict_and_body_is_verbatim(store):
    created = store.create(**payload())
    path = store.root / created["slug"] / "versions/1/sections/role.md"
    path.write_text('---\ntitle: "Role"\n---\nfirst\n---\n<trender type="include" path="x" />\n', encoding="utf-8")
    data = store.read_version(created["slug"], 1)
    assert data["sections"][0]["text"] == 'first\n---\n<trender type="include" path="x" />\n'
    path.write_text('---\ntitle: "Role"\ntitle: "Again"\n---\nbody', encoding="utf-8")
    with pytest.raises(ValueError):
        store.get(created["slug"])


def test_symlinks_and_traversal_are_rejected(store, tmp_path):
    item = store.create(**payload())
    outside = tmp_path / "outside"
    outside.mkdir()
    (store.root / item["slug"] / "versions/1/sections/role.md").unlink()
    (store.root / item["slug"] / "versions/1/sections/role.md").symlink_to(outside / "role.md")
    with pytest.raises(ValueError):
        store.get(item["slug"])
    with pytest.raises(ValueError):
        store.get("../outside")


def test_corrupt_type_json_is_not_reset(store):
    item = store.create(**payload())
    path = store.root / item["slug"] / "versions/1/type.json"
    path.write_text("{", encoding="utf-8")
    with pytest.raises(ValueError):
        store.get(item["slug"])


def _save_process(home: str, slug: str, value: str, queue) -> None:
    os.environ["HOME"] = home
    from kollabor_agent.agent_types import AgentTypeConflictError, AgentTypeStore

    data = payload()
    data["sections"][0]["text"] = value
    try:
        AgentTypeStore().save(slug, {**data, "base_version": 1})
        queue.put("saved")
    except AgentTypeConflictError:
        queue.put("conflict")


def test_concurrent_saves_from_same_base_have_one_winner(store, tmp_path):
    item = store.create(**payload())
    ctx = multiprocessing.get_context("spawn")
    queue = ctx.Queue()
    home = str(store.root.parent.parent)
    workers = [ctx.Process(target=_save_process, args=(home, item["slug"], value, queue)) for value in ("A", "B")]
    for worker in workers:
        worker.start()
    outcomes = [queue.get(timeout=10) for _ in workers]
    for worker in workers:
        worker.join(timeout=10)
        assert worker.exitcode == 0
    assert sorted(outcomes) == ["conflict", "saved"]


def test_concurrent_creates_allocate_unique_slugs(store, tmp_path):
    ctx = multiprocessing.get_context("spawn")
    queue = ctx.Queue()
    home = str(store.root.parent.parent)
    workers = [ctx.Process(target=_create_process, args=(home, queue)) for _ in range(2)]
    for worker in workers:
        worker.start()
    results = [queue.get(timeout=10) for _ in workers]
    for worker in workers:
        worker.join(timeout=10)
        assert worker.exitcode == 0
    assert len({result["slug"] for result in results}) == 2


def _create_process(home: str, queue) -> None:
    os.environ["HOME"] = home
    from kollabor_agent.agent_types import AgentTypeStore

    queue.put(AgentTypeStore().create(**payload("Same Name")))


def test_missing_base_file_and_provider_only_section_rejected(store):
    item = store.create(**payload())
    base = store.root / item["slug"] / "versions/1/sections/role.md"
    base.unlink()
    with pytest.raises(ValueError):
        store.get(item["slug"])


def test_below_keeps_a_name_one_level_under_its_root(tmp_path):
    from kollabor_agent.agent_types import _below

    assert _below(tmp_path, "alpha") == tmp_path / "alpha"
    assert _below(tmp_path, "role@openai.md") == tmp_path / "role@openai.md"
    for name in ("", ".", "..", "../alpha", "alpha/beta", "/etc/passwd"):
        with pytest.raises(ValueError):
            _below(tmp_path, name)
