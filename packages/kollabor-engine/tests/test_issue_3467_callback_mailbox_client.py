"""Engine callback client uses one trusted endpoint and bounded responses."""

import inspect
import logging

import httpx
import httpx2
import pytest
from kollabor_engine.mcp_callback_mailbox import create_callback_app
from kollabor_engine.mcp_callback_mailbox_client import CallbackMailboxClient, CallbackMailboxError

SERVICE = "T" * 43


GENERATION = "G" * 43


def generation_mock(handler):
    async def handle(request):
        if request.url.path == "/v1/generation":
            return httpx2.Response(200, json={"generation": GENERATION},
                                   headers={"X-Kollab-Mailbox-Generation": GENERATION})
        response = handler(request)
        if inspect.isawaitable(response):
            response = await response
        response.headers["X-Kollab-Mailbox-Generation"] = GENERATION
        return response

    return httpx2.MockTransport(handle)
RETRIEVAL = "R" * 43
STATE = "S" * 43


@pytest.mark.asyncio
async def test_client_round_trips_a_single_callback_over_explicit_service(caplog):
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.WARNING, logger="httpx")
    app = create_callback_app(SERVICE)
    transport = httpx2.ASGITransport(app=app)
    async with CallbackMailboxClient("https://callback.test/callback", SERVICE, transport=transport) as mailbox:
        await mailbox.arm(STATE, RETRIEVAL)
        assert await mailbox.poll(STATE, RETRIEVAL) is None
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://callback.test"
        ) as browser:
            await browser.get(
                "/callback", params={"state": STATE, "code": "synthetic-code", "iss": "https://issuer.test"}
            )
        assert await mailbox.poll(STATE, RETRIEVAL) == {
            "state": STATE,
            "code": "synthetic-code",
            "issuer": "https://issuer.test",
            "error": None,
        }
        with pytest.raises(CallbackMailboxError):
            await mailbox.poll(STATE, RETRIEVAL)
        await mailbox.cancel(STATE, RETRIEVAL)
    for value in (SERVICE, RETRIEVAL, STATE, "synthetic-code"):
        assert value not in caplog.text


@pytest.mark.asyncio
async def test_client_handles_denial_cancel_and_service_restart():
    app = create_callback_app(SERVICE)
    async with CallbackMailboxClient(
        "https://callback.test/callback", SERVICE, transport=httpx2.ASGITransport(app=app)
    ) as mailbox:
        await mailbox.arm(STATE, RETRIEVAL)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://callback.test"
        ) as browser:
            await browser.get("/callback", params={"state": STATE, "error": "access_denied"})
        assert await mailbox.poll(STATE, RETRIEVAL) == {
            "state": STATE,
            "code": None,
            "issuer": None,
            "error": "access_denied",
        }
        state = "A" * 43
        await mailbox.arm(state, RETRIEVAL)
        await mailbox.cancel(state, RETRIEVAL)
        with pytest.raises(CallbackMailboxError):
            await mailbox.poll(state, RETRIEVAL)
    restarted = create_callback_app(SERVICE)
    async with CallbackMailboxClient(
        "https://callback.test/callback", SERVICE, transport=httpx2.ASGITransport(app=restarted)
    ) as mailbox:
        with pytest.raises(CallbackMailboxError):
            await mailbox.poll(STATE, RETRIEVAL)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "url",
    [
        "http://callback.test/callback",
        "https://user@callback.test/callback",
        "https://callback.test/callback?key=x",
        "https://callback.test/other",
        "https://callback.test/callback#fragment",
    ],
)
async def test_client_rejects_insecure_or_ambiguous_service_configuration(url):
    with pytest.raises(ValueError):
        CallbackMailboxClient(url, SERVICE)
    with pytest.raises(ValueError):
        CallbackMailboxClient("https://callback.test/callback", "short")


@pytest.mark.asyncio
async def test_client_rejects_reused_or_invalid_secrets_before_network():
    requests = []

    async def handle(request):
        requests.append(request)
        return httpx2.Response(500)

    async with CallbackMailboxClient(
        "https://callback.test/callback", SERVICE, transport=generation_mock(handle)
    ) as mailbox:
        for state, secret in ((STATE, STATE), (STATE, SERVICE), (SERVICE, RETRIEVAL), ("short", RETRIEVAL)):
            with pytest.raises(ValueError):
                await mailbox.arm(state, secret)
    assert not requests


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["redirect", "oversized", "oversized_sse", "wrong_type", "wrong_state", "ambiguous"])
async def test_untrusted_or_ambiguous_responses_fail_without_disclosure(kind, caplog):
    caplog.set_level(logging.DEBUG)
    requests = []
    chunks = []

    class LargeStream(httpx2.AsyncByteStream):
        async def __aiter__(self):
            for _ in range(100):
                chunks.append(1)
                yield b"x" * 4096

    async def handle(request):
        requests.append(request.url)
        if kind == "redirect":
            return httpx2.Response(302, headers={"location": "https://elsewhere.test/"})
        if kind == "oversized":
            return httpx2.Response(200, content=b"x" * 40000)
        if kind == "oversized_sse":
            return httpx2.Response(200, stream=LargeStream(), headers={"Content-Type": "text/event-stream"})
        if kind == "wrong_type":
            return httpx2.Response(200, content=b'{"status":"pending"}', headers={"Content-Type": "text/event-stream"})
        if kind == "wrong_state":
            return httpx2.Response(
                200, json={"status": "complete", "state": "W" * 43, "code": "sensitive", "issuer": None, "error": None}
            )
        return httpx2.Response(
            200, content=b'{"status":"pending","status":"complete"}', headers={"Content-Type": "application/json"}
        )

    async with CallbackMailboxClient(
        "https://callback.test/callback", SERVICE, transport=generation_mock(handle)
    ) as mailbox:
        with pytest.raises(CallbackMailboxError) as error:
            await mailbox.poll(STATE, RETRIEVAL)
        assert "sensitive" not in str(error.value)
    assert len(requests) == 1 and requests[0].host == "callback.test"
    if kind == "oversized_sse":
        assert len(chunks) <= 9
    assert all(value not in caplog.text for value in (SERVICE, RETRIEVAL, STATE, "sensitive"))


@pytest.mark.asyncio
async def test_cancel_does_not_treat_an_unrelated_proxy_404_as_mailbox_cleanup():
    async def handle(_request):
        return httpx2.Response(404, content=b"not a mailbox", headers={"Content-Type": "text/html"})

    async with CallbackMailboxClient(
        "https://callback.test/callback", SERVICE, transport=generation_mock(handle)
    ) as mailbox:
        with pytest.raises(CallbackMailboxError):
            await mailbox.cancel(STATE, RETRIEVAL)
