import json
from pathlib import Path

import pytest
from kollabor_engine import agent_models
from test_issue_2312_agent_model_persistence import engine as _engine_fixture  # noqa: F401
from test_issue_2312_agent_model_persistence import start


@pytest.fixture(autouse=True)
def tmp_path_is_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))


@pytest.fixture
def engine_client(request):
    return request.getfixturevalue("_engine_fixture")


def test_recall_rejects_incomplete_or_mistyped_records(tmp_path):
    path = agent_models.store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    key = f"{Path(tmp_path / 'ws').resolve()}\nlapis"
    malformed_records = (
        None,
        "malformed",
        {"model": "m-two", "effort": "high"},
        {"profile": "alpha", "effort": "high"},
        {"profile": "alpha", "model": "m-two"},
        {"profile": 1, "model": "m-two", "effort": "high"},
        {"profile": "alpha", "model": 2, "effort": "high"},
        {"profile": "alpha", "model": "m-two", "effort": 2},
    )

    for record in malformed_records:
        path.write_text(json.dumps({key: record}))
        with pytest.raises(agent_models.StoreUnreadable, match="malformed model-pick record"):
            agent_models.recall("lapis", str(tmp_path / "ws"))


@pytest.mark.asyncio
async def test_malformed_existing_agent_record_stops_start(engine_client):
    path = agent_models.store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    key = f"{Path(engine_client.workspace).resolve()}\nlapis"
    path.write_text(json.dumps({key: {"model": "m-two", "effort": "high"}}))

    response = await start(engine_client, profile="alpha", restore_pick=True)

    assert response.status_code == 409
    assert "saved model choice" in response.json()["detail"]
