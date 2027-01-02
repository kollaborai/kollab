import json
from datetime import datetime
from unittest.mock import patch

from kollabor_engine.routes.sessions import _last_activity


def test_last_activity_tracks_messages_and_tools_but_not_metadata(tmp_path):
    path = tmp_path / "chat.jsonl"

    def add(kind, timestamp, **extra):
        with path.open("a") as stream:
            stream.write(json.dumps({"type": kind, "timestamp": timestamp, **extra}) + "\n")

    def epoch(value):
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()

    first = "2026-01-01T00:00:00Z"
    second = "2026-01-01T00:01:00Z"
    third = "2026-01-01T00:02:00Z"
    add("user", first, message={"role": "user", "content": "hello"})
    assert _last_activity(path) == epoch(first)
    with patch("pathlib.Path.open", side_effect=AssertionError("unchanged file opened")):
        assert _last_activity(path) == epoch(first)
    add("conversation_metadata", second)
    add("system", second, subtype="settings")
    assert _last_activity(path) == epoch(first)
    add("assistant", second, message={"role": "assistant", "content": "hello"})
    assert _last_activity(path) == epoch(second)
    add("system", third, subtype="tool_result", toolUseID="1", tool_result={})
    assert _last_activity(path) == epoch(third)


def _record(timestamp, content="hello"):
    return json.dumps({"type": "user", "timestamp": timestamp, "message": {"role": "user", "content": content}}) + "\n"


def test_a_time_without_a_zone_is_local_as_the_log_once_wrote_it(tmp_path):
    path = tmp_path / "old.jsonl"
    path.write_text(_record("2026-07-01T12:00:00"))
    assert _last_activity(path) == datetime(2026, 7, 1, 12).timestamp()


def test_a_last_message_larger_than_the_scan_window_still_counts(tmp_path):
    path = tmp_path / "large.jsonl"
    path.write_text(_record("2026-01-01T00:00:00Z") + _record("2026-01-01T00:05:00Z", "x" * (9 << 20)))
    assert _last_activity(path) == 1767225900


def test_reading_the_list_creates_no_folder_and_survives_a_damaged_one(tmp_path, monkeypatch):
    from kollabor_engine.routes.sessions import _stamp_last_activity

    from kollabor_config import config_utils

    monkeypatch.setattr(config_utils, "get_config_directory_candidates", lambda: [tmp_path / "state"])
    rows = [{"workspace": str(tmp_path), "conversation_id": "never"}]
    _stamp_last_activity(rows)
    assert rows[0]["last_activity"] is None and not (tmp_path / "state").exists()

    def damaged(*args, **kwargs):
        raise config_utils.ProjectStateLocationError("not a regular directory")

    monkeypatch.setattr(config_utils, "get_project_data_dir_candidates", damaged)
    _stamp_last_activity(rows)
    assert rows[0]["last_activity"] is None


async def test_list_sessions_stamps_local_discovered_and_offline(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from kollabor_engine.history_store import read_history_from_disk_async
    from kollabor_engine.routes import sessions

    from kollabor_config import config_utils

    folder = tmp_path / "conversations"
    folder.mkdir()
    path = folder / "conversation.jsonl"
    path.write_text(json.dumps({"type": "user", "timestamp": "2026-01-01T00:00:00Z"}) + "\n")
    row = {"session_id": "local", "workspace": str(tmp_path), "conversation_id": "conversation"}
    found = [{"session_id": "discovered", "workspace": str(tmp_path), "session_log": str(path)}]
    registry = {"local": SimpleNamespace(session_id="local", to_dict=lambda: dict(row))}

    async def nothing(*args, **kwargs):
        return {}

    monkeypatch.setattr(config_utils, "get_project_data_dir_candidates", lambda *a, **k: [tmp_path])
    monkeypatch.setattr(sessions, "_reap_dead_sessions", nothing)
    monkeypatch.setattr(sessions, "get_session_registry", lambda: registry)
    monkeypatch.setattr(sessions.HubBridge, "discover_sessions", lambda *a, **k: found)
    monkeypatch.setattr(sessions, "get_daemon_pool", lambda: SimpleNamespace(owns=lambda row: False))

    def stamp(rows, found):
        for row in rows:
            row["instance"] = row["session_id"]

    monkeypatch.setattr(sessions.hidden_agents, "stamp_instances", stamp)
    monkeypatch.setattr(sessions.hidden_agents, "visible", lambda instances: [])
    monkeypatch.setattr(sessions, "plugin_agents_by_pid", lambda path: {})
    monkeypatch.setattr(
        sessions.sidebar_order, "read_order_state", lambda: SimpleNamespace(order=[], revision=0, warning=None)
    )
    monkeypatch.setattr(sessions.sidebar_dock, "revision", lambda: 0)
    monkeypatch.setattr(sessions, "_network_snapshot", nothing)
    monkeypatch.setattr(sessions, "_network_view", lambda network: {})
    monkeypatch.setattr(sessions, "merge_view_and_memberships", lambda network: network)
    monkeypatch.setattr(sessions, "_mark_local_network_agents", lambda network, registry, pool: network)
    monkeypatch.setattr(
        sessions,
        "_offline_agents",
        lambda found, registry: [{"identity": "away", "workspace": str(tmp_path), "last_ran": 42}],
    )
    result = await sessions.list_sessions()
    assert [r["last_activity"] for r in result["sessions"]] == [1767225600, 1767225600]
    assert result["discovered"][0]["last_activity"] == 1767225600
    assert result["offline"][0]["last_activity"] is None

    async def history():
        return {"history": await read_history_from_disk_async(folder, "conversation")}

    registry["local"].get_history_nonblocking = history
    monkeypatch.setattr(sessions, "_conversations_dir", lambda: folder)
    await sessions.get_history("local")
    assert (await sessions.list_sessions())["sessions"][0]["last_activity"] == 1767225600
