"""WebUI port selection skips real listeners and keeps explicit ports fixed."""

import socket

from kollabor.cli import _webui_port_candidates


def _free_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def test_default_candidates_skip_multiple_real_listeners():
    first = _free_port()
    listeners = []
    try:
        for port in (first, first + 1):
            listener = socket.socket()
            try:
                listener.bind(("127.0.0.1", port))
            except OSError:
                listener.close()
                return  # The OS assigned a port at the end of its ephemeral range.
            listeners.append(listener)

        candidates = _webui_port_candidates(first, fixed=False, tries=4)
        assert candidates[0] == first + 2
        assert first not in candidates and first + 1 not in candidates
    finally:
        for listener in listeners:
            listener.close()


def test_explicit_port_is_unavailable_when_a_real_listener_owns_it():
    port = _free_port()
    listener = socket.socket()
    listener.bind(("127.0.0.1", port))
    try:
        assert _webui_port_candidates(port, fixed=True) == []
    finally:
        listener.close()


def test_free_default_port_is_preserved():
    port = _free_port()
    assert _webui_port_candidates(port, fixed=False, tries=1) == [port]
