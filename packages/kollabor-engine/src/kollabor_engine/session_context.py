"""Trusted identity and stream lifecycle shared across engine request boundaries."""

from contextvars import ContextVar
from dataclasses import dataclass

SESSION_READ_CONTEXT_SCOPE_KEY = "kollabor_engine.session_read_context"
PHONE_STREAM_REVOKED = object()
# The paired phone whose request runs now; "" for everything done at the computer.
current_phone: ContextVar[str] = ContextVar("kollabor_engine.current_phone", default="")


@dataclass(eq=False, slots=True)
class SessionReadContext:
    """Server-derived local owner and approved PhoneLink identity for one pairing."""

    owner_id: str
    phone_id: str
    timezone: str | None = None
    language: str | None = None
    revoked: bool = False
