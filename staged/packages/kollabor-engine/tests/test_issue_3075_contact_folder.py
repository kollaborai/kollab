"""A sidebar contact says which folder's network accepted it, so its row can open Knocks there (#3075)."""

from kollabor_engine.network_aggregate import _merge_contacts


def test_a_contact_carries_the_folder_of_its_network():
    blocks = [
        {"id": "a", "folder": "/work", "_contacts": [{"key": "dd", "label": "friend-desk"}]},
        {"id": "b", "_contacts": [{"key": "ee", "label": "other"}]},
    ]
    assert _merge_contacts(blocks) == [
        {"key": "dd", "label": "friend-desk", "folder": "/work"},
        {"key": "ee", "label": "other"},
    ]
