"""Persistent per-agent spend limits and derived chat state."""

import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Callable

from kollabor_config.file_lock import locked_file

logger = logging.getLogger(__name__)


class SpendLimit:
    """Keep a limit per agent while reading cost from the active conversation."""

    def __init__(
        self,
        data_dir: Path,
        agent_name: Callable[[], str],
        session_stats: dict,
        price_known: Callable[[], bool],
    ) -> None:
        self.path = Path(data_dir) / "spend-limits.json"
        self._agent_name = agent_name  # the hub gives an agent its name after the start
        self.session_stats = session_stats
        self._price_known = price_known

    def _read(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("expected an object")
            return data
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            logger.warning("Could not read spend limits from %s: %s", self.path, exc)
            return {}

    @property
    def limit_usd(self) -> int | None:
        name = self._agent_name()
        value = self._read().get(name) if name else None
        return value if type(value) is int and 1 <= value <= 1000 else None

    def set(self, usd: int | None) -> None:
        if usd is not None and (type(usd) is not int or not 1 <= usd <= 1000):
            raise ValueError("limit must be a whole number from 1 to 1000 or None")
        if not self._agent_name():
            raise ValueError("this agent has no name yet, so it cannot have a spend limit")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with locked_file(self.path.with_name(self.path.name + ".lock"), private=True):
            limits = self._read()
            if usd is None:
                limits.pop(self._agent_name(), None)
            else:
                limits[self._agent_name()] = usd
            name = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w", encoding="utf-8", dir=self.path.parent,
                    prefix=".spend-limits-", delete=False,
                ) as temporary:
                    name = temporary.name
                    json.dump(limits, temporary)
                    temporary.write("\n")
                os.replace(name, self.path)
            finally:
                if name is not None and os.path.exists(name):
                    os.unlink(name)

    @property
    def used_usd(self) -> float:
        return float(self.session_stats.get("total_cost_usd", 0.0) or 0.0) + float(
            self.session_stats.get("total_estimated_cost_usd", 0.0) or 0.0
        )

    @property
    def price_known(self) -> bool:
        return bool(self._price_known())

    def paused_after(self, cost_usd: float) -> bool:
        """Whether the agent is at its limit once a call of this cost is counted too."""
        limit = self.limit_usd
        return limit is not None and (not self.price_known or self.used_usd + cost_usd >= limit)

    @property
    def paused(self) -> bool:
        return self.paused_after(0.0)

    @property
    def pause_text(self) -> str:
        """Why the agent is paused, for people."""
        if not self.price_known:
            return "Paused: no known price for this model."
        return f"Paused at the ${self.limit_usd} spend limit."

    def state(self) -> dict:
        limit = self.limit_usd
        used = self.used_usd
        known = self.price_known
        return {
            "limit_usd": limit,
            "used_usd": used,
            "price_known": known,
            "paused": limit is not None and (not known or used >= limit),
        }
