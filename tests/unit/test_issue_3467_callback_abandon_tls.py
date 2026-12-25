"""Callback cleanup works through the bounded client over loopback TLS."""

import hashlib
import logging

import httpx
import pytest
from kollabor_engine.mcp_callback_mailbox_client import CallbackMailboxClient, CallbackMailboxError

from tests.unit.test_issue_3467_mcp_phone_mailbox_e2e import callback_target as _callback_target

callback_target = _callback_target


@pytest.mark.asyncio
async def test_abandon_tombstones_a_callback_without_retrieval_secret(callback_target, caplog):
    state, secret, service = "S" * 43, "R" * 43, "T" * 43
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.WARNING, logger="httpx")
    caplog.set_level(logging.WARNING, logger="httpx2")
    async with CallbackMailboxClient(
        callback_target["uri"], service, transport=callback_target["transport"]
    ) as mailbox:
        await mailbox.arm(state, secret)
        async with httpx.AsyncClient(**callback_target["browser"]) as browser:
            response = await browser.get("/callback", params={"state": state, "code": "fixture-private-code"})
            assert response.status_code == 200
        await mailbox.abandon_digest(hashlib.sha256(state.encode("ascii")).hexdigest())
        with pytest.raises(CallbackMailboxError):
            await mailbox.poll(state, secret)
        with pytest.raises(CallbackMailboxError):
            await mailbox.arm(state, secret)
    assert all(value not in caplog.text for value in (state, secret, service, "fixture-private-code"))
