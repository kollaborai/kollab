"""Push frames are bounded, private, and do not hold up relay traffic."""

import base64
import secrets

import pytest
from aiohttp.test_utils import TestClient, TestServer
from nacl.signing import SigningKey

from plugins.hub import relay_service as relay


@pytest.mark.asyncio
async def test_unavailable_push_and_invalid_frame():
    app = relay.create_app(relay.RelayConfig("https://relay.example", "a" * 32, dev_in_memory=True))
    async with TestClient(TestServer(app)) as client:
        status = await (await client.get('/relay/v1/phone/status')).json()
        assert status['push'] == []
        ws = await client.ws_connect(relay.WEBSOCKET_PATH)
        challenge = await ws.receive_json()
        key = SigningKey.generate()
        room, session = secrets.token_hex(32), secrets.token_hex(16)
        public = key.verify_key.encode().hex()
        message = relay._registration_message("https://relay.example", challenge['nonce'], public, room, session)
        await ws.send_json({'type': 'register', 'key': public, 'room': room, 'session': session,
                            'signature': key.sign(message).signature.hex()})
        assert (await ws.receive_json())['type'] == 'registered'
        await ws.receive_json()
        frame = {'type': 'push', 'id': 'b' * 32, 'platform': 'ios', 'token': 'a' * 64,
                 'sealed': base64.b64encode(b'secret').decode(), 'replace': 'c' * 16}
        await ws.send_json(frame)
        assert await ws.receive_json() == {'type': 'push_result', 'id': 'b' * 32, 'result': 'unavailable'}
        frame['token'] = 'not-a-token'
        await ws.send_json(frame)
        assert await ws.receive_json() == {'type': 'error', 'id': 'b' * 32, 'code': 'invalid_frame'}
        assert not next(iter(app['relay_state'].connections)).speaks_knocks
        await ws.close()
