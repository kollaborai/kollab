import time
from unittest.mock import patch

import pytest

from kollabor.state.local import LocalStateService


@pytest.mark.asyncio
async def test_daemon_uptime_includes_sleep_and_survives_clock_rollback():
    service = LocalStateService(None, None, started_at=time.monotonic() - 10)
    service._resolve_git_branch = lambda cwd: ""
    now = time.time()
    with patch("time.time", return_value=now + 36000):
        slept = await service.get_system_info()
    assert 36000 <= slept.daemon_uptime_seconds < 36020
    with patch("time.time", return_value=now - 36000):
        rollback = await service.get_system_info()
    assert 10 <= rollback.daemon_uptime_seconds < 30


@pytest.mark.asyncio
async def test_a_given_start_counts_by_both_clocks():
    service = LocalStateService(None, None, started_at=time.monotonic() - 7200)
    service._resolve_git_branch = lambda cwd: ""
    with patch("time.time", return_value=time.time() + 36000):
        slept = await service.get_system_info()
    assert 43200 <= slept.daemon_uptime_seconds < 43220
