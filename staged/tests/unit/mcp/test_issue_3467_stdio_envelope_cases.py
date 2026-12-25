"""JSON-RPC envelope validation preserves valid requests and responses."""

import pytest

from kollabor_agent.mcp_stdio_transport import _valid_envelope


@pytest.mark.parametrize('message', [
    {'jsonrpc': '2.0', 'method': 'notifications/example'},
    {'jsonrpc': '2.0', 'id': 0, 'method': 'example', 'params': {}},
    {'jsonrpc': '2.0', 'id': 'a', 'result': {}},
    {'jsonrpc': '2.0', 'id': 1, 'error': {'code': -32601, 'message': 'missing'}},
])
def test_accepts_valid_envelopes(message):
    assert _valid_envelope(message)


@pytest.mark.parametrize('message', [
    {'jsonrpc': '2.0', 'id': False, 'method': 'example'},
    {'jsonrpc': '2.0', 'id': 1, 'method': 'example', 'result': {}},
    {'jsonrpc': '2.0', 'id': 1, 'result': {}, 'error': {}},
    {'jsonrpc': '2.0', 'id': 1, 'error': {'code': True, 'message': 'bad'}},
    {'jsonrpc': '2.0', 'id': 1, 'error': {'code': -1, 'message': 5}},
    {'jsonrpc': '2.0', 'id': 1, 'method': 'example', 'params': None},
    {'jsonrpc': '1.0', 'id': 1, 'result': {}},
    {'jsonrpc': '2.0', 'result': {}},
])
def test_rejects_invalid_envelopes(message):
    assert not _valid_envelope(message)
