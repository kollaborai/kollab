"""Daily relay join counts follow stored installation receipts."""

from datetime import datetime, timezone

import pytest

from tests.unit.test_relay_enrollment import (
    relay_client as relay_client,
)
from tests.unit.test_relay_enrollment import (
    test_full_pairing_mailbox_is_key_pinned_idempotent_and_non_authorizing as pairing,
)


@pytest.mark.asyncio
async def test_finished_pairing_counts_once(relay_client):
    await pairing(relay_client)
    day = datetime.now(timezone.utc).date().isoformat()
    response = await relay_client.get('/relay/v1/metrics')
    assert f'relay_devices_joined{{day="{day}"}} 1\n' in await response.text()


@pytest.mark.asyncio
async def test_days_and_read_failure(relay_client, monkeypatch):
    from datetime import date

    from plugins.hub import relay_backend, relay_service

    backend = relay_client.app['relay_state'].backend
    day = date(2027, 1, 1)
    monkeypatch.setattr(relay_backend, '_utc_today', lambda: day)
    monkeypatch.setattr(relay_service, '_utc_today', lambda: date(2027, 1, 2))
    for number in range(2):
        offer = str(number)
        backend.enrollment_offers[offer] = {
            '_expires_monotonic': float('inf'),
            'destination_key': 'device',
            'decision_round_id': 'round',
        }
        assert await backend.submit_enrollment_install_ack(
            offer, round_id='round', destination_key='device',
            frame={}, content_digest='digest',
        ) == 'stored'
        day = date(2027, 1, 2)
    assert await backend.devices_joined() == {'2027-01-01': 1, '2027-01-02': 1}
    backend._devices_joined['2026-12-02'] = 7
    backend._devices_joined['2027-01-03'] = 8
    response = await relay_client.get('/relay/v1/metrics')
    body = await response.text()
    assert 'relay_devices_joined{day="2027-01-01"} 1\n' in body
    assert 'relay_devices_joined{day="2027-01-02"} 1\n' in body
    assert '2026-12-02' not in body and '2027-01-03' not in body

    async def unavailable():
        raise relay_backend.RelayBackendError('unavailable')

    monkeypatch.setattr(backend, 'devices_joined', unavailable)
    response = await relay_client.get('/relay/v1/metrics')
    body = await response.text()
    assert response.status == 200 and 'relay_backend_ready ' in body
    assert 'relay_devices_joined' not in body


@pytest.mark.asyncio
async def test_count_failure_does_not_lose_receipt(relay_client, monkeypatch, caplog):
    backend = relay_client.app['relay_state'].backend
    backend.enrollment_offers['offer'] = {
        '_expires_monotonic': float('inf'),
        'destination_key': 'device', 'decision_round_id': 'round',
    }

    async def fail():
        raise RuntimeError('private device offer')

    monkeypatch.setattr(backend, '_increment_devices_joined', fail)
    assert await backend.submit_enrollment_install_ack(
        'offer', round_id='round', destination_key='device',
        frame={'receipt': 'opaque'}, content_digest='digest',
    ) == 'stored'
    assert backend.enrollment_offers['offer']['install_ack_frame'] == {'receipt': 'opaque'}
    assert 'joined' in caplog.text.lower()
    assert 'private device offer' not in caplog.text


@pytest.mark.asyncio
async def test_redis_workers_share_counts_and_survive_backend_recreation():
    import asyncio
    import shutil
    import tempfile

    from plugins.hub.relay_backend import RedisRelayBackend, RelayLimits

    redis = pytest.importorskip('redis.asyncio')
    server = shutil.which('redis-server')
    if not server:
        pytest.skip('redis-server is unavailable')
    redis_dir = tempfile.mkdtemp(prefix='kollab-redis-', dir='/tmp')
    socket_path = f'{redis_dir}/redis.sock'
    process = await asyncio.create_subprocess_exec(
        server, '--port', '0', '--unixsocket', socket_path, '--save', '',
        '--appendonly', 'no', stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    client = redis.Redis(unix_socket_path=socket_path, decode_responses=True)
    try:
        while True:
            line = await asyncio.wait_for(process.stdout.readline(), timeout=10)
            if b'Ready to accept connections' in line:
                break
            assert line, 'redis-server exited before becoming ready'
        first = RedisRelayBackend('redis://unused', 'a', cluster=False, limits=RelayLimits())
        second = RedisRelayBackend('redis://unused', 'b', cluster=False, limits=RelayLimits())
        first._redis = second._redis = client
        for number, backend in enumerate((first, second)):
            offer = str(number)
            await client.hset(backend._enrollment_key(offer), mapping={
                'destination_key': 'device', 'decision_round_id': 'round',
            })
            args = dict(round_id='round', destination_key='device', frame={}, content_digest='digest')
            assert await backend.submit_enrollment_install_ack(offer, **args) == 'stored'
            assert await first.submit_enrollment_install_ack(offer, **args) == 'duplicate'
        day = datetime.now(timezone.utc).date().isoformat()
        assert await second.devices_joined() == {day: 2}
        recreated = RedisRelayBackend('redis://unused', 'c', cluster=False, limits=RelayLimits())
        recreated._redis = client
        assert await recreated.devices_joined() == {day: 2}
        assert await client.hgetall('kollab:relay:joined') == {day: '2'}
    finally:
        await client.aclose()
        if process.returncode is None:
            process.terminate()
        await process.wait()
        shutil.rmtree(redis_dir, ignore_errors=True)
