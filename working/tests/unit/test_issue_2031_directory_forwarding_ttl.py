"""Directory reads remain available when a routed hop takes several seconds."""

from __future__ import annotations

import pytest

from plugins.hub import peer_transport
from tests.unit.test_mesh_network import (
    build_mesh3,
    close_mesh3,
    link_everything,
)


@pytest.mark.asyncio
async def test_directory_lookup_survives_a_slow_transit_hop(tmp_path, monkeypatch):
    mesh = await build_mesh3(tmp_path)
    try:
        await link_everything(mesh)
        clock = {"now": peer_transport.time.time()}
        monkeypatch.setattr(peer_transport.time, "time", lambda: clock["now"])
        send_forward = mesh.b.mesh._send_forward_to_peer

        async def advance_peer_clock(peer_key, frame, *, timeout, before_send=None):
            clock["now"] += 4
            return await send_forward(
                peer_key, frame, timeout=timeout, before_send=before_send
            )

        mesh.b.mesh._send_forward_to_peer = advance_peer_clock

        await mesh.a.bridge._rpc_directory({"peer": "", "cached": False})
        rows = {row["handle"]: row for row in await mesh.a.bridge.remote_agents()}

        assert set(rows) == {"koordinator@srv-b", "peridot@srv-c"}
    finally:
        await close_mesh3(mesh)
