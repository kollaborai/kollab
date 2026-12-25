"""Security regressions for relay admission and enrollment lookup codes (#2064)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from plugins.hub import enrollment_codes, relay_backend, relay_service
from plugins.hub.relay_backend import InMemoryBackend, RelayLimits

NODE_ID = "a" * 32


@pytest.mark.asyncio
async def test_enrollment_rate_limit_groups_ipv6_addresses_by_56(monkeypatch):
    backend = InMemoryBackend(NODE_ID, RelayLimits())
    state = SimpleNamespace(
        shutting_down=False,
        ready=True,
        backend=backend,
        config=SimpleNamespace(trusted_proxies=frozenset()),
    )
    monkeypatch.setattr(relay_service, "ENROLLMENT_RATE_LIMIT", 1)
    monkeypatch.setattr(
        relay_service,
        "_source_ip",
        lambda request, _trusted: request.source_ip,
    )

    await relay_service._consume_enrollment_request_rate(
        SimpleNamespace(source_ip="2001:db8:12:3400::1"),
        state,
        endpoint="enrollment_lookup_handler",
    )
    with pytest.raises(relay_service._EnrollmentHTTPError) as error:
        await relay_service._consume_enrollment_request_rate(
            SimpleNamespace(source_ip="2001:db8:12:34ff::1"),
            state,
            endpoint="enrollment_lookup_handler",
        )

    assert error.value.status == 429


@pytest.mark.asyncio
async def test_connection_quota_groups_ipv6_addresses_by_56():
    backend = InMemoryBackend(
        NODE_ID, RelayLimits(max_connections_per_source=1)
    )

    first = await backend.reserve_connection("1" * 32, "2001:db8:12:3400::1")
    second = await backend.reserve_connection("2" * 32, "2001:db8:12:34ff::1")

    assert first is not None
    assert second is None


@pytest.mark.asyncio
async def test_enrollment_rate_index_exhaustion_does_not_block_knock(monkeypatch):
    monkeypatch.setattr(relay_backend, "ENROLLMENT_MAX_RATE_SOURCES", 1)
    backend = InMemoryBackend(NODE_ID, RelayLimits())
    state = SimpleNamespace(backend=backend)
    client = relay_service.PeerConnection(None, "2001:db8::1")

    assert await backend.consume_enrollment_rate("e" * 64, limit=10, window_ms=60_000)
    assert await relay_service._admit_knock(state, client, "knock")



def test_lookup_tag_uses_scrypt(monkeypatch):
    original_scrypt = enrollment_codes.hashlib.scrypt
    calls = []

    def tracked_scrypt(*args, **kwargs):
        calls.append(kwargs.copy())
        return original_scrypt(*args, **kwargs)

    monkeypatch.setattr(enrollment_codes.hashlib, "scrypt", tracked_scrypt)
    secret = enrollment_codes.parse_short_enrollment_code("ABCD-1234")

    tag = enrollment_codes.derive_enrollment_lookup_tag(secret, "https://relay.example")

    assert tag == enrollment_codes.derive_enrollment_lookup_tag(
        secret, "https://relay.example"
    )
    assert tag != enrollment_codes.derive_enrollment_lookup_tag(
        secret, "https://other.example"
    )
    assert calls
    assert all(call.get("n") == 16_384 for call in calls)
