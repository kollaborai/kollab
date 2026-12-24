"""What one machine knows about the shared login, without a token in sight.

    python peek.py                 digest, mode, sharer, maker, list states, notices said
    python peek.py refresh AT      read the login now, refresh it at that time, as a second program would
    python peek.py logout          what `/login logout` runs
    python peek.py forget          a computer that never signed in
"""

import asyncio
import hashlib
import json
import sys
import time
from pathlib import Path

HOME = Path.home() / ".kollab"
login = HOME / "oauth" / "openai.json"


def look() -> dict:
    out = {"digest": "", "mode": "", "shared_by": "", "made_by": "", "off": (HOME / "oauth" / "openai.off").exists()}
    if login.exists():
        data = json.loads(login.read_text())
        out["digest"] = hashlib.sha256(data["access_token"].encode()).hexdigest()[:12]
        out["mode"] = oct(login.stat().st_mode & 0o777)
        out["shared_by"] = str(data.get("shared_by") or "")[:12]
        out["made_by"] = str(data.get("made_by") or "")[:12]
    for path in HOME.rglob("*.json"):
        try:
            state = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(state, dict) and "login_group" in state:
            group = state["login_group"]
            out["list"] = sorted(group.get("devices", {}).values())
            out["told"] = state["login_told"]
    return out


async def force() -> dict:
    from kollabor_ai.oauth import OAuthTokenStorage

    storage = OAuthTokenStorage()
    before = await storage.read_login("openai")
    seen = before.access_token
    await asyncio.sleep(max(0.0, float(sys.argv[2]) - time.time()))
    result = await storage.refresh_now("openai", made_by="", expect=lambda now: now.access_token == seen)
    return {"status": result.status}


async def logout() -> dict:
    from kollabor_ai.oauth import OAuthTokenStorage

    return {"cleared": await OAuthTokenStorage().logout("openai")}


async def forget() -> dict:
    for name in ("openai.json", "openai.prev.json", "openai.off", "openai.ignored"):
        (HOME / "oauth" / name).unlink(missing_ok=True)
    return {}


step = {"refresh": force, "logout": logout, "forget": forget}.get(sys.argv[1] if len(sys.argv) > 1 else "")
print(json.dumps(asyncio.run(step()) if step else look()))
