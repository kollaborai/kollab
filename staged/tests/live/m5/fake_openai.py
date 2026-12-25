"""A stand-in for auth.openai.com and chatgpt.com: a refresh token works once.

    python fake_openai.py serve <cert_dir>      TLS on :443, controls on 127.0.0.1:8088
    python fake_openai.py ctl <path>            GET one control, print its JSON

Controls: /log, /set?identity=X (the next login is this account), /spend (every
live refresh token is dead), /tokens (every token handed out, for the leak scan).
Test harness only.
"""

import base64
import json
import os
import ssl
import sys
import time
import urllib.request
from pathlib import Path

from aiohttp import web

sys.path.insert(0, "/harness")
HOSTS = ("auth.openai.com", "chatgpt.com")
AGE = int(os.environ.get("M5_TOKEN_AGE", "400"))  # new tokens are this old, so a window comes soon
STATE = {"identity": "person", "live": {}, "access": {}, "log": [], "tokens": [], "count": 0}


def part(value) -> str:
    return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")


def mint(identity: str) -> dict:
    STATE["count"] += 1
    now = int(time.time())
    auth = {"chatgpt_account_id": f"acct-{identity}", "chatgpt_account_user_id": identity, "chatgpt_plan_type": "plus"}
    claims = {"iat": now - AGE, "exp": now + 864000, "n": STATE["count"], "https://api.openai.com/auth": auth}
    access = f"{part({'alg': 'none'})}.{part(claims)}.{part('sig')}"
    refresh = f"rt_{os.urandom(24).hex()}"
    STATE["live"][refresh] = identity
    STATE["access"][access] = identity
    STATE["tokens"] += [access, refresh]
    return {"access_token": access, "refresh_token": refresh, "id_token": access, "expires_in": 864000}


def note(request, what: str, **more) -> None:
    STATE["log"].append({"at": round(time.time(), 1), "from": request.remote, "what": what, **more})


async def usercode(_request):
    return web.json_response({"device_auth_id": "d", "user_code": "ABCD-EFGH", "interval": 1})


async def device_token(_request):
    return web.json_response({"authorization_code": "code", "code_verifier": "verifier"})


async def token(request):
    form = await request.post()
    if form.get("grant_type") == "authorization_code":
        note(request, "login", identity=STATE["identity"])
        return web.json_response(mint(STATE["identity"]))
    identity = STATE["live"].pop(form.get("refresh_token", ""), None)
    if identity is None:
        note(request, "refresh_refused")
        return web.json_response({"error": {"code": "refresh_token_reused"}}, status=401)
    note(request, "refresh")
    return web.json_response(mint(identity))


def bearer(request):
    return STATE["access"].get(request.headers.get("Authorization", "").removeprefix("Bearer "))


async def models(request):
    if bearer(request) is None:
        return web.json_response({"detail": "unauthorized"}, status=401)
    levels = [{"effort": "low", "description": "low"}]
    model = {
        "slug": "gpt-5.5", "display_name": "GPT-5.5", "context_window": 200000, "visibility": "list",
        "supported_in_api": True, "default_reasoning_level": "low", "supported_reasoning_levels": levels,
    }
    return web.json_response({"models": [model]})


async def responses(request):
    identity = bearer(request)
    note(request, "turn" if identity else "turn_refused")
    if identity is None:
        return web.json_response({"error": {"message": "unauthorized", "code": "token_invalid"}}, status=401)
    text = f"pong for {identity}"
    item = {
        "id": "msg_1", "type": "message", "role": "assistant", "status": "completed",
        "content": [{"type": "output_text", "text": text, "annotations": []}],
    }
    base = {"id": "resp_1", "object": "response", "created_at": int(time.time()), "model": "gpt-5.5", "output": []}
    usage = {
        "input_tokens": 1, "output_tokens": 1, "total_tokens": 2,
        "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0},
    }
    where = {"item_id": "msg_1", "output_index": 0, "content_index": 0}
    events = [
        {"type": "response.created", "response": {**base, "status": "in_progress"}},
        {"type": "response.output_item.added", "output_index": 0, "item": {**item, "content": []}},
        {"type": "response.content_part.added", **where, "part": {**item["content"][0], "text": ""}},
        {"type": "response.output_text.delta", **where, "delta": text},
        {"type": "response.output_text.done", **where, "text": text},
        {"type": "response.output_item.done", "output_index": 0, "item": item},
        {"type": "response.completed", "response": {**base, "status": "completed", "output": [item], "usage": usage}},
    ]
    reply = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
    await reply.prepare(request)
    for number, event in enumerate(events):
        data = json.dumps({**event, "sequence_number": number})
        await reply.write(f"event: {event['type']}\ndata: {data}\n\n".encode())
    await reply.write_eof()
    return reply


async def control(request):
    what = request.match_info["what"]
    if what == "set":
        STATE["identity"] = request.query["identity"]
    elif what == "spend":
        STATE["live"].clear()
    elif what == "tokens":
        return web.json_response(STATE["tokens"])
    return web.json_response(STATE["log"])


def serve(certs: Path) -> None:
    from tls_proxy import make_certs

    contexts = {}
    for host in HOSTS:
        make_certs(host, certs / host)
        contexts[host] = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        contexts[host].load_cert_chain(certs / host / "cert.pem", certs / host / "key.pem")
    # One bundle: the machines trust the real roots plus these two throwaway ones.
    roots = Path(ssl.get_default_verify_paths().openssl_cafile)
    bundle = "".join((certs / host / "ca.pem").read_text() for host in HOSTS)
    (certs / "bundle.pem").write_text((roots.read_text() if roots.exists() else "") + bundle)

    def pick(sock, name, _context):
        sock.context = contexts.get(name, contexts[HOSTS[0]])

    front = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    front.load_cert_chain(certs / HOSTS[0] / "cert.pem", certs / HOSTS[0] / "key.pem")
    front.sni_callback = pick

    app = web.Application()
    app.router.add_post("/api/accounts/deviceauth/usercode", usercode)
    app.router.add_post("/api/accounts/deviceauth/token", device_token)
    app.router.add_post("/oauth/token", token)
    app.router.add_get("/backend-api/codex/models", models)
    app.router.add_post("/backend-api/codex/responses", responses)
    controls = web.Application()
    controls.router.add_get("/{what}", control)

    async def main():
        import asyncio

        for application, host, port, context in ((app, "0.0.0.0", 443, front), (controls, "127.0.0.1", 8088, None)):
            runner = web.AppRunner(application)
            await runner.setup()
            await web.TCPSite(runner, host, port, ssl_context=context).start()
        await asyncio.Event().wait()

    import asyncio

    asyncio.run(main())


if __name__ == "__main__":
    if sys.argv[1] == "serve":
        serve(Path(sys.argv[2]))
    else:
        print(urllib.request.urlopen(f"http://127.0.0.1:8088/{sys.argv[2]}", timeout=5).read().decode())
