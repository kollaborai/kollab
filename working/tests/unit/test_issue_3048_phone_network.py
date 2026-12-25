"""A paired phone may use the network Halt panels; their folder passes the engine's folder rule (#3048)."""

import pytest
from kollabor_engine import phone_link

HALT_ROUTES_A_PHONE_MAY_CALL = [
    ("GET", "/network/halt/connect-halt"),
    ("GET", "/network/halt/connect-halt-new"),
    ("POST", "/network/halt/connect-halt/actions/halt_new"),
    ("POST", "/network/halt/connect-halt-new/actions/halt"),
]

NETWORK_PATHS_THAT_ARE_NOT_ROUTES = [
    ("POST", "/network/halt/connect-halt-new/actions/halt/extra"),
    ("DELETE", "/network/halt/connect-halt-new"),
    ("GET", "/network/halt/connect"),
    ("GET", "/network/status"),
]


@pytest.mark.parametrize(("method", "path"), HALT_ROUTES_A_PHONE_MAY_CALL)
def test_a_phone_may_halt_and_look_at_the_halt_panels(method, path):
    assert phone_link.management_route_allowed(method, path)


@pytest.mark.parametrize(("method", "path"), NETWORK_PATHS_THAT_ARE_NOT_ROUTES)
def test_network_paths_the_app_does_not_call_are_refused(method, path):
    assert not phone_link.management_route_allowed(method, path)


def test_other_roots_are_not_affected_by_the_management_policy():
    assert phone_link.management_route_allowed("POST", "/sessions/s1/messages")
    assert phone_link.management_route_allowed("GET", "/update/check")


def test_network_is_a_phone_root():
    assert "network" in phone_link.API_ROOTS


class _Request:
    def __init__(self, folder):
        self.query_params = {} if folder is None else {"folder": folder}


def test_a_halt_folder_outside_the_allowed_roots_is_refused(monkeypatch, tmp_path):
    from kollabor_engine.routes import panels

    from kollabor.panels import PanelError

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    with pytest.raises(PanelError):
        panels._halt_target("connect-halt", _Request("/"))


def test_a_halt_request_without_a_folder_is_refused(tmp_path, monkeypatch):
    from kollabor_engine.routes import panels

    from kollabor.panels import PanelError

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    with pytest.raises(PanelError):
        panels._halt_target("connect-halt", _Request(None))
