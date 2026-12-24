"""Sealed, tool-free review of a reported goal completion."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

logger = logging.getLogger(__name__)

# Appended to every reviewer prompt, the user's own included, so an edited prompt
# cannot break the verdict the driver reads from the first line.
VERDICT_FORMAT = (
    "Answer with exactly one verdict on the first line: MET, NOT MET, or IMPOSSIBLE."
)
ATTEMPTS = 3  # one call plus two retries for a transient provider error


@dataclass
class ReviewResult:
    verdict: Literal["met", "not_met", "impossible", "error"]
    reasons: list[str]
    model: str | None


def load_reviewer_prompt(config):
    return (
        config.get("goals.reviewer_prompt", "")
        or Path(__file__).with_name("reviewer_prompt.md").read_text()
    )


def resolve_reviewer_profile(config, profile_manager, goal_profile_name=None):
    name = config.get("goals.reviewer_profile", "") or goal_profile_name
    if name:
        profile = profile_manager.get_profile(name) if profile_manager else None
        if profile is None:
            logger.warning("Reviewer profile %r not found", name)
            return None
        return profile.to_dict()
    # Existing persisted goals without a saved profile identity keep the
    # current fallback; newly created goals always carry their selected name.
    profile = profile_manager.get_active_profile() if profile_manager else None
    return profile.to_dict() if profile else None


async def review_goal(
    objective: str,
    transcript: str,
    evidence: list[dict],
    prompt: str,
    profile_data: dict,
    sleep=asyncio.sleep,
) -> ReviewResult:
    from kollabor_ai.providers.registry import (
        ProviderRegistry,
        create_config_from_profile,
    )

    model = profile_data.get("model") if profile_data else None
    try:
        if not profile_data:
            raise ValueError("no reviewer profile available")
        provider = await ProviderRegistry.get_provider(
            create_config_from_profile(dict(profile_data))
        )
        messages = [
            {"role": "system", "content": f"{prompt.rstrip()}\n\n{VERDICT_FORMAT}"},
            {
                "role": "user",
                "content": (
                    f"Objective:\n{objective}\n\nCited evidence:\n"
                    f"{json.dumps(evidence, default=str)}\n\nTranscript:\n{transcript[-60000:]}"
                ),
            },
        ]
        verdicts = {"MET": "met", "NOT MET": "not_met", "IMPOSSIBLE": "impossible"}
        for attempt in range(ATTEMPTS):
            try:
                response = await provider.call(messages=messages)
                content = (
                    response.get_text_content()
                    if hasattr(response, "get_text_content")
                    else str(response)
                )
                lines = [line.strip() for line in content.splitlines() if line.strip()]
                first = re.sub(r"[^\w\s]+$", "", lines[0]).strip().upper() if lines else ""
                if first not in verdicts:
                    raise ValueError(f"invalid reviewer verdict: {first or '(empty)'}")
                return ReviewResult(verdicts[first], lines[1:], model)
            except Exception as exc:  # noqa: BLE001 - provider and verdict errors retry
                if attempt == ATTEMPTS - 1:
                    return ReviewResult("error", [str(exc) or type(exc).__name__], model)
                logger.warning("goal reviewer call failed (%s); retrying", exc)
                await sleep(2 * (attempt + 1))
    except Exception as exc:
        return ReviewResult("error", [str(exc) or type(exc).__name__], model)
