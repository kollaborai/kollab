"""A test app must not keep the monkeypatched session registry in the sidebar route."""

import pytest


def test_stream_test_client_does_not_leak_its_session_registry() -> None:
    from test_chat_stream_routes import _install_client

    patch = pytest.MonkeyPatch()
    client, _session = _install_client(patch, bypass_auth=True)
    patch.undo()

    try:
        response = client.get("/sidebar/hidden")
    finally:
        client.close()

    assert response.status_code == 200
    assert response.json() == {"hidden": []}
