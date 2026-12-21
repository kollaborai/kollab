"""The plugin list never shows the BasePlugin class as a plugin (#3062)."""


def test_base_class_is_not_listed_as_a_plugin(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    from kollabor_plugins.registry import plugin_entries

    entries = plugin_entries()
    assert entries, "no plugins were discovered"
    assert [e["id"] for e in entries if e["id"] == "base"] == []
    assert [e["name"] for e in entries if e["name"] == "Base"] == []
