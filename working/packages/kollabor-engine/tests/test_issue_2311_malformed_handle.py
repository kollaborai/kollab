"""#2311: a session id with "@" is never reserved as a local session.

An id with "@" names an agent on another computer. A valid handle is opened there
(open_named_session) or refused with 503. One that is not a handle comes back as
nothing, so the create route must not go on to make a local session under it.
"""

import pytest
from fastapi import HTTPException
from kollabor_engine.routes import sessions as sessions_routes


@pytest.mark.parametrize("session_id", ["koordinator@my mac", "koordinator@box.local", "@box", "koordinator@"])
def test_an_id_with_an_at_sign_is_never_reserved_locally(session_id):
    with pytest.raises(HTTPException) as caught:
        sessions_routes._reserve_session_id({}, session_id)

    assert caught.value.status_code == 400
    assert session_id not in sessions_routes._pending_session_ids


def test_a_plain_requested_id_is_still_reserved():
    reserved = sessions_routes._reserve_session_id({}, "issue-2311-plain")
    try:
        assert reserved == "issue-2311-plain"
    finally:
        sessions_routes._release_session_id(reserved)
