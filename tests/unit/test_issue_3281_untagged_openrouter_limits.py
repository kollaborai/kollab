"""Each OpenRouter id has the limits that its own row states, with a tag such as :tee and without (#3281)."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from kollabor.panels.llm import default_max_tokens, model_registry_info
from kollabor_ai import model_registry
from plugins import context_compaction_plugin as compaction

from .test_compaction_dual_gate import _make_auto_plugin, _wire_profile

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "update_model_directory.py"

_spec = importlib.util.spec_from_file_location(
    "kollab_update_model_directory_3281", SCRIPT
)
assert _spec and _spec.loader
upd = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = upd
_spec.loader.exec_module(upd)

DEEPSEEK = "deepseek/deepseek-v4.1-flash-1017"
DEEPSEEK_TEE = DEEPSEEK + ":tee"
INKLING = "thinkingmachines/inkling-2-small"
INKLING_TEE = INKLING + ":tee"

# (context_window, max_output) the shipped registry must hold: the documented
# caps on untagged ids, and the other limits of tagged ids from the catalog.
SHIPPED_LIMITS = {
    "deepseek/deepseek-v4.1-flash-1017": (1048576, 393216),
    "deepseek/deepseek-v4.1-flash-1017:tee": (1048576, 393216),
    "deepseek/deepseek-v4.1-flash-1214": (1048576, 384000),
    "deepseek/deepseek-v4.1-flash-1214:tee": (1048576, 65536),
    "~deepseek/deepseek-flash-latest": (1048576, 384000),
    "~deepseek/deepseek-flash-latest:tee": (1048576, 65536),
    "thinkingmachines/inkling-2-small": (1048576, 943718),
    "thinkingmachines/inkling-2-small:tee": (524288, 471859),
    "moonshotai/kimi-k3": (1048576, 943718),
    "moonshotai/kimi-k3:batch": (1048576, 16384),
    "moonshotai/kimi-k3:tee": (1048576, 65535),
    "~moonshotai/kimi-latest": (1048576, 943718),
    "~moonshotai/kimi-latest:tee": (1048576, 65535),
    "qwen/qwen3.7-plus": (1000000, 131072),
    "qwen/qwen3.7-plus:batch": (262144, 131072),
    "nvidia/nemotron-3-ultra-550b-a55b": (262144, 235929),
    "nvidia/nemotron-3-ultra-550b-a55b:free": (1000000, 65536),
    "qwen/qwen3.6-27b": (262144, 32768),
    "qwen/qwen3.6-27b:tee": (262144, 65536),
}


def _row(model_id, context, output):
    return {
        "id": model_id,
        "context_length": context,
        "top_provider": {"max_completion_tokens": output},
    }


def test_untagged_id_keeps_its_own_output_cap_beside_a_lower_tee_cap():
    rows = [_row(DEEPSEEK, 1048576, 393216), _row(DEEPSEEK_TEE, 1048576, 65536)]

    for ordered in (rows, list(reversed(rows))):
        additions, _ = upd.merge_sources({"models": {}}, {}, {"data": ordered})

        assert additions[DEEPSEEK]["max_output"] == 393216
        assert additions[DEEPSEEK_TEE]["max_output"] == 65536


def test_tagged_id_with_a_lower_window_gets_its_own_window():
    rows = [_row(INKLING, 1048576, 943718), _row(INKLING_TEE, 524288, 471859)]

    for ordered in (rows, list(reversed(rows))):
        additions, _ = upd.merge_sources({"models": {}}, {}, {"data": ordered})

        assert additions[INKLING]["context_window"] == 1048576
        assert additions[INKLING]["max_output"] == 943718
        assert additions[INKLING_TEE]["context_window"] == 524288
        assert additions[INKLING_TEE]["max_output"] == 471859


def test_tagged_id_with_a_higher_limit_gets_it_too():
    rows = [_row("acme/model", 1000, 900), _row("acme/model:tee", 2000, 500), _row("acme/model:batch", 1000, 950)]

    for ordered in (rows, list(reversed(rows))):
        additions, _ = upd.merge_sources({"models": {}}, {}, {"data": ordered})

        limits = {name: (entry["context_window"], entry["max_output"]) for name, entry in additions.items()}
        assert limits == {"acme/model": (1000, 900), "acme/model:tee": (2000, 500), "acme/model:batch": (1000, 950)}


def test_a_tagged_id_with_the_same_limits_needs_no_entry():
    rows = [_row("acme/model", 1000, 900), _row("acme/model:tee", 1000, 900), _row("acme/model:free", None, None)]

    additions, _ = upd.merge_sources({"models": {}}, {}, {"data": rows})

    assert list(additions) == ["acme/model"]


@pytest.mark.parametrize("gone", [False, True])
def test_a_tag_that_starts_like_another_one_does_not_get_its_limits(monkeypatch, gone):
    # The lookup takes the longest entry that an id starts with, also one whose row is gone from the catalog.
    free = {"provider": "openrouter", "context_window": 100, "max_output": 100}
    rows = [_row("acme/model", 1000, 900), _row("acme/model:free-extra", 1000, 900)]
    rows += [] if gone else [_row("acme/model:free", 100, 100)]

    for ordered in (rows, list(reversed(rows))):
        data = {"models": {"acme/model:free": dict(free)} if gone else {}}
        upd.apply_merge(data, {}, {"data": ordered}, "2026-12-25")
        monkeypatch.setattr(model_registry, "get_model_registry", lambda: data)
        monkeypatch.setattr(compaction, "_MODEL_REGISTRY", data)
        plugin = _make_auto_plugin()

        for model, window in (("acme/model", 1000), ("acme/model:free", 100), ("acme/model:free-extra", 1000)):
            _wire_profile(plugin, model, "openrouter")
            assert model_registry.resolve_context_window(model, "openrouter") == window, model
            assert plugin._resolve_context_window() == window, model


@pytest.mark.parametrize("shorter", [None, {}, {"max_output": 50}])
def test_an_unknown_cap_is_not_taken_from_an_entry_with_a_shorter_name(monkeypatch, shorter):
    # The shorter one is new in this refresh, gets its cap in it, or had it before.
    known = {"provider": "openrouter", "context_window": 1000}
    data = {"models": {} if shorter is None else {"acme/model": {**known, **shorter}, "acme/model-2": dict(known)}}
    rows = [_row("acme/model", 1000, 50), _row("acme/model-2", 1000, None), _row("acme/model-2:tee", 1000, None)]
    monkeypatch.setattr(model_registry, "get_model_registry", lambda: data)

    for ordered in (rows, list(reversed(rows))):
        upd.apply_merge(data, {}, {"data": ordered}, "2026-12-25")

        caps = [model_registry._lookup_field(row["id"], "max_output") for row in rows]
        assert caps == [50, None, None]


def test_what_a_tagged_row_stated_outlives_a_lower_untagged_limit():
    data = {"models": {}}
    for output, tee in ((1000, 900), (50, 900), (1000, None)):
        rows = [_row("acme/model", 1000, output), _row("acme/model:tee", 1000, tee)]
        upd.apply_merge(data, {}, {"data": rows}, "2026-12-25")

        assert data["models"]["acme/model"]["max_output"] == output
        assert data["models"]["acme/model:tee"]["max_output"] == 900


def test_a_later_refresh_keeps_the_entry_of_a_tagged_id_current():
    data = {"models": {}}
    for output, tee in ((1000, 100), (50, 50), (1000, 1000), (1000, 100)):
        rows = [_row("acme/model", 1048576, output), _row("acme/model:tee", 1048576, tee)]
        upd.apply_merge(data, {}, {"data": rows}, "2026-12-25")

        assert data["models"]["acme/model"]["max_output"] == output
        assert data["models"]["acme/model:tee"]["max_output"] == tee


def test_a_new_tagged_entry_starts_from_the_untagged_entry():
    # A lookup of the tagged id gave the untagged entry until now, so nothing of it may get lost.
    known = {
        "provider": "openrouter",
        "context_window": 1000,
        "max_output": 1000,
        "supports_vision": True,
        "supports_sampling": False,
        "effort_levels": ["low", "high"],
        "notes": "Checked by hand.",
    }
    data = {"models": {"acme/model": dict(known)}}
    rows = [_row("acme/model", None, 1000), _row("acme/model:tee", None, 100)]

    upd.apply_merge(data, {}, {"data": rows}, "2026-12-25")

    # Exactly that, so a capability nobody stated stays unknown.
    assert data["models"]["acme/model:tee"] == {**known, "max_output": 100}


def test_an_untagged_entry_keeps_the_limits_its_row_leaves_out():
    known = {"provider": "openrouter", "context_window": 1000, "max_output": 1000}
    data = {"models": {"acme/model": dict(known)}}
    rows = [{"id": "acme/model"}, _row("acme/model:tee", 100, 100)]

    upd.apply_merge(data, {}, {"data": rows}, "2026-12-25")

    assert data["models"]["acme/model"] == known
    assert data["models"]["acme/model:tee"]["context_window"] == 100
    assert data["models"]["acme/model:tee"]["max_output"] == 100


@pytest.mark.parametrize("known", [{}, {"acme/model": {"provider": "openrouter", "context_window": 1000}}])
def test_an_unknown_cap_of_the_untagged_id_stays_unknown(known):
    data = {"models": known}
    rows = [_row("acme/model", 1000, None), _row("acme/model:tee", 1000, 100)]

    upd.apply_merge(data, {}, {"data": rows}, "2026-12-25")

    assert "max_output" not in data["models"]["acme/model"]
    assert data["models"]["acme/model:tee"]["max_output"] == 100


@pytest.mark.parametrize("states", [{"supports_vision": True, "pricing_in": 2.0}, {}])
def test_a_tagged_entry_keeps_what_its_own_row_does_not_state(states):
    # A field that it lacks stays unknown: the untagged row says nothing about it.
    untagged = {"provider": "openrouter", "context_window": 1000, "max_output": 1000}
    tagged = {**untagged, "max_output": 100, **states}
    data = {"models": {"acme/model": dict(untagged), "acme/model:tee": dict(tagged)}}
    row = _row("acme/model", 1000, 1000)
    row["architecture"] = {"input_modalities": ["text"]}
    row["pricing"] = {"prompt": "0.00001"}

    upd.apply_merge(data, {}, {"data": [row, {"id": "acme/model:tee"}]}, "2026-12-25")

    assert data["models"]["acme/model"]["pricing_in"] == 10.0
    assert data["models"]["acme/model"]["supports_vision"] is False
    assert data["models"]["acme/model:tee"] == tagged


def test_the_form_suggests_no_more_output_than_the_model_takes(monkeypatch):
    # The loadout form proposes default_output and refuses a value above max_output. A refresh moves only the limit.
    entry = {"provider": "openrouter", "context_window": 1000, "max_output": 1000, "default_output": 500}
    data = {"models": {"acme/model": entry}}
    monkeypatch.setattr(model_registry, "get_model_registry", lambda: data)
    suggested = []

    for own, tee in ((1000, 900), (1000, 100), (200, 100), (1000, 900)):
        rows = [_row("acme/model", 1000, own), _row("acme/model:tee", 1000, tee)]
        upd.apply_merge(data, {}, {"data": rows}, "2026-12-25")
        suggested.append([default_max_tokens(name) for name in ("acme/model", "acme/model:tee")])

    assert suggested == [[500, 500], [500, 100], [200, 100], [500, 500]]


def test_a_price_that_the_tagged_row_no_longer_names_is_cleared():
    entry = {"provider": "openrouter", "context_window": 1000, "max_output": 1000, "pricing_in": 5.0}
    data = {"models": {"acme/model": dict(entry), "acme/model:tee": {**entry, "max_output": 100}}}
    rows = [
        {**_row("acme/model", 1000, 1000), "pricing": {"prompt": "0.000005"}},
        {**_row("acme/model:tee", 1000, 100), "pricing": {"prompt": "unknown"}},
    ]

    upd.apply_merge(data, {}, {"data": rows}, "2026-12-25")

    assert data["models"]["acme/model"]["pricing_in"] == 5.0
    assert data["models"]["acme/model:tee"]["pricing_in"] is None


def test_shipped_registry_has_the_documented_and_tagged_limits():
    models = json.loads((REPO / "bundles" / "data" / "models.json").read_text())[
        "models"
    ]

    for model_id, (window, output) in SHIPPED_LIMITS.items():
        assert models[model_id]["context_window"] == window, model_id
        assert models[model_id]["max_output"] == output, model_id


def test_a_persons_own_entry_counts_for_the_tagged_ids_too(tmp_path, monkeypatch):
    own = tmp_path / "models.json"
    monkeypatch.setattr(
        model_registry, "resolve_global_path", lambda *parts: tmp_path.joinpath(*parts)
    )

    def window(entries):
        own.write_text(json.dumps({"models": entries}))
        monkeypatch.setattr(model_registry, "_REGISTRY", None)
        return model_registry.resolve_context_window(INKLING_TEE, "openrouter")

    mine = {"provider": "openrouter", "context_window": 200000}
    assert window({INKLING: mine}) == 200000
    assert window({INKLING: mine, INKLING_TEE: {**mine, "context_window": 9000}}) == 9000
    assert window({"acme/other": mine}) == 524288


@pytest.mark.parametrize("spell", [str.lower, str.upper])
def test_a_persons_own_entry_counts_in_any_spelling(tmp_path, monkeypatch, spell):
    # The lookup does not look at upper and lower case, so a bundled entry must not answer before a person's own.
    monkeypatch.setattr(
        model_registry, "resolve_global_path", lambda *parts: tmp_path.joinpath(*parts)
    )
    monkeypatch.setattr(model_registry, "_REGISTRY", None)
    mine = {"provider": "openrouter", "context_window": 200000}
    tagged = {**mine, "context_window": 9000}
    entries = {spell(INKLING): mine, spell(INKLING_TEE): tagged}
    (tmp_path / "models.json").write_text(json.dumps({"models": entries}))

    assert model_registry.resolve_context_window(INKLING, "openrouter") == 200000
    assert model_registry.resolve_context_window(INKLING_TEE, "openrouter") == 9000
    assert entries.items() <= model_registry.get_model_registry()["models"].items()


def test_compaction_reads_a_persons_own_entry_the_same_way(tmp_path, monkeypatch):
    mine = {"provider": "openrouter", "context_window": 200000}
    (tmp_path / "models.json").write_text(json.dumps({"models": {INKLING: mine}}))
    monkeypatch.setattr(
        compaction, "resolve_global_path", lambda *parts: tmp_path.joinpath(*parts)
    )

    models = compaction._load_model_registry()["models"]

    assert models[INKLING] == mine
    assert INKLING_TEE not in models


@pytest.mark.parametrize("spell", [str.lower, str.upper])
def test_compaction_counts_on_a_persons_own_entry(tmp_path, monkeypatch, spell):
    mine = {"provider": "openrouter", "context_window": 200000}
    (tmp_path / "models.json").write_text(json.dumps({"models": {spell(INKLING): mine}}))
    monkeypatch.setattr(
        compaction, "resolve_global_path", lambda *parts: tmp_path.joinpath(*parts)
    )
    monkeypatch.setattr(compaction, "_MODEL_REGISTRY", compaction._load_model_registry())
    plugin = _make_auto_plugin()

    for model in (INKLING, INKLING_TEE):
        _wire_profile(plugin, model, "openrouter")
        assert plugin._resolve_context_window() == 200000, model


@pytest.mark.parametrize("own", [[], {"models": []}, {"models": None}, {"provider_defaults": []}])
def test_compaction_starts_with_a_malformed_own_file(tmp_path, monkeypatch, own):
    (tmp_path / "models.json").write_text(json.dumps(own))
    monkeypatch.setattr(
        compaction, "resolve_global_path", lambda *parts: tmp_path.joinpath(*parts)
    )

    assert compaction._load_model_registry()["models"][INKLING]["max_output"] == 943718


@pytest.mark.parametrize("spell", [str.lower, str.upper])
def test_a_reader_of_one_exact_id_gets_a_persons_own_entry(tmp_path, monkeypatch, spell):
    # The model panel asks for the id as the provider lists it, in lower case.
    monkeypatch.setattr(
        model_registry, "resolve_global_path", lambda *parts: tmp_path.joinpath(*parts)
    )
    monkeypatch.setattr(model_registry, "_REGISTRY", None)
    mine = {"provider": "openrouter", "max_output": 9000}
    (tmp_path / "models.json").write_text(json.dumps({"models": {spell(INKLING): mine}}))

    assert model_registry_info(INKLING) == mine


def test_a_reader_of_one_exact_id_gets_the_bundled_entry_without_an_own_one(monkeypatch):
    monkeypatch.setattr(model_registry, "_REGISTRY", None)

    assert model_registry_info(INKLING)["max_output"] == 943718
    assert model_registry_info(INKLING_TEE)["max_output"] == 471859


def test_lookup_reports_the_tagged_window_and_the_untagged_window(monkeypatch):
    monkeypatch.setattr(model_registry, "_REGISTRY", None)

    assert model_registry.resolve_context_window(INKLING, "openrouter") == 1048576
    assert model_registry.resolve_context_window(INKLING_TEE, "openrouter") == 524288
