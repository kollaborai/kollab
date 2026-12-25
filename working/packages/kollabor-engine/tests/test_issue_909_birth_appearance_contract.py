"""Cross-language gem birth appearance contract backed by a shared corpus."""

import json
from pathlib import Path

import kollabor_engine.gem_appearance as gem_appearance  # type: ignore[import-not-found]

CORPUS = (
    Path(__file__).resolve().parents[3]
    / "tests/fixtures/gem-birth-appearance.v1.json"
)


def test_engine_births_match_the_shared_complete_appearance_corpus(appearance_store):
    corpus = json.loads(CORPUS.read_text(encoding="utf-8"))
    cases = corpus["cases"]

    gem_appearance.record_births(case["name"] for case in cases)

    born = gem_appearance.load_appearance()["born"]
    for case in cases:
        # JSON round-tripping normalizes tuple colors to the stored list form.
        actual = json.loads(json.dumps(born[case["name"]]))
        assert actual == case["engine"], case["name"]


def test_engine_birth_names_follow_the_ascii_slug_identity_boundary(appearance_store):
    unsupported = ["éclair", "gem-🪩", "a\u0301"]

    gem_appearance.record_births(unsupported)

    assert gem_appearance.load_appearance()["born"] == {}
