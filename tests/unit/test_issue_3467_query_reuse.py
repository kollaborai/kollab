"""Unchanged HTTP URL queries should retain their protected credential."""

from kollabor_agent.mcp_url_secret import protect_url_query, resolve_url_query
from kollabor_ai import profile_manager


def test_reentered_query_reuses_only_the_same_endpoint_and_value(monkeypatch):
    vault = {}
    writes = []

    def save(key, value):
        writes.append(key)
        vault[key] = value
        return True

    monkeypatch.setattr(profile_manager, "_keyring_get", vault.get)
    monkeypatch.setattr(profile_manager, "_keyring_set", save)
    original = "https://example.test/mcp?token=fixture-one"
    url, ref = protect_url_query(original)
    previous = {"url": url, "url_query_secret": ref}

    assert protect_url_query(original, previous) == (url, ref)
    assert len(writes) == 1
    assert resolve_url_query(previous)["url"] == original

    changed_url, changed_ref = protect_url_query("https://example.test/mcp?token=fixture-two", previous)
    assert changed_url == url
    assert changed_ref != ref
    other_url, other_ref = protect_url_query("https://other.test/mcp?token=fixture-one", previous)
    assert other_url == "https://other.test/mcp"
    assert other_ref not in (ref, changed_ref)
    assert len(writes) == 3


def test_reentry_can_recover_when_old_query_is_missing(monkeypatch):
    vault = {}
    monkeypatch.setattr(profile_manager, "_keyring_get", vault.get)
    monkeypatch.setattr(profile_manager, "_keyring_set", lambda key, value: vault.__setitem__(key, value) or True)
    previous = {"url": "https://example.test/mcp", "url_query_secret": "mcp-url-query-" + "a" * 32}
    url, ref = protect_url_query("https://example.test/mcp?token=reentered", previous)
    assert ref != previous["url_query_secret"]
    assert resolve_url_query({"url": url, "url_query_secret": ref})["url"].endswith("?token=reentered")
