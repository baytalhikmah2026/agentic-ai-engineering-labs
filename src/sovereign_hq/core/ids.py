"""Short, readable, unique IDs such as apv-3f9c2a1b."""

from datetime import UTC, datetime
from uuid import uuid4


def new_id(prefix: str) -> str:
    """Return a new ID: the prefix, a dash and 8 random hexadecimal characters."""
    return f"{prefix}-{uuid4().hex[:8]}"


def now_iso() -> str:
    """The current time in UTC as text, for example 2026-11-16T09:30:00+00:00."""
    return datetime.now(UTC).isoformat(timespec="seconds")
