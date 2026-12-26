"""Two independent clients of one engine share navigation, never messages."""

import asyncio
import json

import pytest
from httpx import ASGITransport, AsyncClient
from kollabor_engine.phone_link import PhoneLink
from kollabor_engine.server import create_app


def engine():
    return AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test")


def snapshot():
    return {
        "revision": 0,
        "pins": ['["pos","/dev","ruby"]', '["pos","/dev","opal"]', '["pos","/dev","jade"]'],
        "rows": [1, 2],
        "rooms": [{
            "id": "room-" + "a" * 24, "name": "Review",
            "members": [
                {"id": "a", "gem": "ruby", "name": "Ruby", "instance": "a1", "location": "/dev"},
                {"id": "b", "gem": "opal", "name": "Opal", "location": "/dev",
                 "device": "desk", "network": "work"},
            ],
        }],
    }


@pytest.mark.asyncio
async def test_phone_restores_desktop_layout_and_room_after_restart():
    for method in ("GET", "POST"):
        PhoneLink._validate_http_request(method, "/sidebar/dock", [], 0)
    async with engine() as desktop:
        assert (await desktop.get("/sessions")).json()["dock_revision"] == 0
        saved = await desktop.post("/sidebar/dock", json=snapshot())
        assert saved.status_code == 200
        assert saved.json() == dict(snapshot(), revision=1)
    async with engine() as phone:
        assert (await phone.get("/sessions")).json()["dock_revision"] == 1
        assert (await phone.get("/sidebar/dock")).json() == saved.json()
        cleared = await phone.post("/sidebar/dock", json={"revision": 1, "pins": [], "rows": None, "rooms": []})
        assert cleared.status_code == 200
    async with engine() as desktop:
        assert (await desktop.post("/sidebar/dock", json=saved.json())).status_code == 409
        assert (await desktop.get("/sidebar/dock")).json() == cleared.json()


@pytest.mark.asyncio
async def test_removing_pins_or_rooms_closes_only_that_import_even_if_an_old_client_omits_the_flag():
    async with engine() as client:
        assert (await client.post("/sidebar/dock", json=snapshot())).status_code == 200
        remove_pin = dict(snapshot(), revision=1, pins=snapshot()["pins"][:2], rows=[1, 1])
        saved = (await client.post("/sidebar/dock", json=remove_pin)).json()
        assert saved["pins_removed"] is True and not saved.get("rooms_removed")
        remove_room = dict(remove_pin, revision=2, rooms=[])
        assert (await client.post("/sidebar/dock", json=remove_room)).status_code == 200
    async with engine() as phone:
        saved = (await phone.get("/sidebar/dock")).json()
        assert saved["pins_removed"] is True and saved["rooms_removed"] is True


@pytest.mark.asyncio
async def test_concurrent_clients_never_overwrite_each_other():
    async with engine() as client:
        responses = await asyncio.gather(*(
            client.post("/sidebar/dock", json=dict(snapshot(), rows=rows)) for rows in ([1, 2], [2, 1])
        ))
        assert sorted(r.status_code for r in responses) == [200, 409]
        assert (await client.get("/sidebar/dock")).json() == next(r.json() for r in responses if r.is_success)


@pytest.mark.asyncio
async def test_reject_invalid_rows_room_identity_private_payload_and_local_settings():
    room = snapshot()["rooms"][0]
    async with engine() as client:
        for patch in (
            {"revision": True}, {"pins": ["a", "a", "b"]}, {"rows": [1, 1]}, {"rows": [0, 3]},
            {"rows": [True, 2]}, {"rooms": [room, room]}, {"rooms": [dict(room, name="  ")]},
            {"rooms": [dict(room, members=room["members"][:1] * 2)]},
            {"rooms": [dict(room, messages=["private"])]}, {"options": {"motion": False}},
        ):
            assert (await client.post("/sidebar/dock", json={**snapshot(), **patch})).status_code == 422
        assert (await client.get("/sidebar/dock")).json()["revision"] == 0


@pytest.mark.asyncio
async def test_damaged_dock_preserves_file_and_session_list(tmp_path, monkeypatch):
    from kollabor_engine import sidebar_dock

    path = tmp_path / "broken.json"
    monkeypatch.setattr(sidebar_dock, "dock_path", lambda: path)
    path.write_text(json.dumps({"revision": 4}))
    async with engine() as client:
        listing = await client.get("/sessions")
        assert listing.status_code == 200 and listing.json()["dock_revision"] is None
        assert (await client.get("/sidebar/dock")).status_code == 422
        assert (await client.post("/sidebar/dock", json=snapshot())).status_code == 422
    assert json.loads(path.read_text()) == {"revision": 4}
