"""Which model answers when the user talks, and the words that need no model (#3506).

A spoken stop or goodbye is the whole line, never a word inside one: "stop the server"
and "say goodbye to her" are ordinary requests.
"""

from __future__ import annotations

import re
from typing import Any, Optional

RESPONDER_KEY = "kollabor.llm.jobs.voice.use"
_POLITE = r"(?:(?:ok(?:ay)?|please|no|all right|alright|thanks?|thank you|well|great)[ ,.!]+)*"
_STOP = re.compile(
    _POLITE + r"(?:stop|cancel|abort)"
    r"(?:[ ,.!]+(?:it|that|this|now|please|everything|stop))*[ .!]*",
    re.IGNORECASE,
)
_GOODBYE = re.compile(
    _POLITE + r"(?:good ?bye|bye(?:[ -]?bye)?|stop listening|that(?:['’]?s| is) all"
    r"|good ?night|see you(?: later)?|talk to you later|go to sleep)"
    r"(?:[ ,.!]+(?:now|for now|then|please|thanks?|thank you|bye|good ?bye|everyone))*[ .!]*",
    re.IGNORECASE,
)
STOP_LINE = "Okay, stopping."


def responder_model(config: Any) -> Optional[str]:
    """Voice job Profile name, or the Default job Profile when Voice is unset.

    A Profile name carries its own provider profile (endpoint and credentials),
    so spoken words may be answered on a different provider than the chat's.
    Resolution is the /llm one: an explicit loadout, else an implicit per-provider
    model. No kollabor.llm.fast_model fallback: that key holds a bare model id for
    compaction and dreaming, which is not a loadout name.
    """
    from kollabor_ai.jobs import get_jobs

    if config is None:
        return None
    jobs = get_jobs(config)
    return jobs["voice"].use or jobs["default"].use or None


def is_stop(text: str) -> bool:
    """The whole line asks the agent to stop: "stop", "okay, cancel that", "abort"."""
    return _STOP.fullmatch(text.strip()) is not None


def is_goodbye(text: str) -> bool:
    """The whole line ends the talk: "goodbye", "okay, that's all, thanks", "stop listening"."""
    return _GOODBYE.fullmatch(text.strip()) is not None
