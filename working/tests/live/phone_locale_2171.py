#!/usr/bin/env python3
"""phone_locale_2171.py: does a real model see and use the phone's locale line (#2171)?

  phone_locale_2171.py <profile name> [config.json]

Builds one turn with Kollab's request builder, once with the phone line in the
message's model-only context and once without, and asks the model which time
zone and language the user has. PASS when it names Asia/Tokyo and ja only with
the line. The config defaults to ~/.kollab/config.json; it is only read.

Run it with HOME set to a scratch folder whose .kollab/oauth is a link to your
real ~/.kollab/oauth, so a sign-in refresh lands in the real folder and nothing
else is written to your home.
"""
import asyncio
import json
import os
import sys

from kollabor_engine.routes.messages import phone_locale_context_line
from kollabor_engine.routes.profiles import _DictConfig
from kollabor_engine.session_context import SessionReadContext

from kollabor_ai.api_communication_service import APICommunicationService
from kollabor_ai.profile_manager import LLMProfile

QUESTION = (
    "Which IANA time zone is the user in, and which language code should replies use? "
    "Reply on one line as: <zone> | <language code>. If you were not told, reply: unknown | unknown"
)


async def ask(profile, line):
    service = APICommunicationService(
        config=_DictConfig({"kollabor.llm.enable_streaming": False}), raw_conversations_dir=None, profile=profile
    )
    if not await service.initialize():
        raise RuntimeError(service._provider_error or "provider failed to initialize")
    try:
        message = {"role": "user", "content": QUESTION}
        if line:
            message["metadata"] = {"injected_context": line}
        return (await service.call_llm(conversation_history=[message])).strip()
    finally:
        await service.shutdown()


async def main():
    name = sys.argv[1]
    path = sys.argv[2] if len(sys.argv) > 2 else os.path.expanduser("~/.kollab/config.json")
    with open(path) as f:
        data = json.load(f)["kollabor"]["llm"]["profiles"][name]
    profile = LLMProfile.from_dict(name, data)
    phone = SessionReadContext(owner_id="probe", phone_id="probe", timezone="Asia/Tokyo", language="ja-JP")
    line = phone_locale_context_line(phone)
    with_line, without = await ask(profile, line), await ask(profile, None)
    print(f"model: {profile.model}\nline: {line}\nwith the line: {with_line}\nwithout it: {without}")
    ok = "asia/tokyo" in with_line.lower() and "ja" in with_line.lower() and "tokyo" not in without.lower()
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
