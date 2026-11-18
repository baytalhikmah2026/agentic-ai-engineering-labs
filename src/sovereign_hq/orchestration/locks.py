"""Locks in Redis: one agent per record at a time, fixed order, timeouts and a watchdog."""

import random
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

PREFIX = "shq:lock:"

# Delete the lock only if it still holds our token: checking and deleting in one atomic step.
RELEASE = """
if redis.call("get", KEYS[1]) == ARGV[1] then
    return redis.call("del", KEYS[1])
end
return 0
"""


class LockTimeout(RuntimeError):
    """The locks could not all be taken in time; nothing is held."""


class LockManager:
    """A small distributed lock manager on Redis (SET NX PX + a compare-and-delete script)."""

    def __init__(self, client: Any) -> None:
        self.client = client
        self._release = client.register_script(RELEASE)

    def acquire(self, name: str, owner: str, ttl_ms: int = 5000) -> str | None:
        """Try once. Returns a token if we got the lock, None if someone else holds it."""
        token = f"{owner}:{uuid.uuid4().hex[:8]}"
        if self.client.set(PREFIX + name, token, nx=True, px=ttl_ms):
            return token
        return None

    def release(self, name: str, token: str) -> bool:
        """Give the lock back, but only our own: an expired lock may already belong to another."""
        return bool(self._release(keys=[PREFIX + name], args=[token]))

    @contextmanager
    def hold(
        self, names: list[str], owner: str, ttl_ms: int = 5000, timeout_s: float = 3.0
    ) -> Iterator[None]:
        """Take several locks in sorted order (no deadlock), wait at most timeout_s, then work."""
        held: list[tuple[str, str]] = []
        deadline = time.monotonic() + timeout_s
        try:
            for name in sorted(set(names)):
                while (token := self.acquire(name, owner, ttl_ms)) is None:
                    if time.monotonic() > deadline:
                        raise LockTimeout(f"{owner} could not lock {name} in {timeout_s} s.")
                    time.sleep(random.uniform(0.01, 0.05))  # back off a little, then retry
                held.append((name, token))
            yield
        finally:
            for name, token in reversed(held):
                self.release(name, token)

    def watchdog(self) -> list[str]:
        """Remove abandoned locks (no expiry at all) and report every lock that is held."""
        report = []
        for key in self.client.scan_iter(f"{PREFIX}*"):
            ttl = self.client.pttl(key)
            if ttl == -1:
                self.client.delete(key)
                report.append(f"{key}: abandoned (no expiry), removed")
            elif ttl > 0:
                report.append(f"{key}: held by {self.client.get(key)}, {ttl} ms left")
        return report


def book_slots(client: Any, locks: LockManager | None, agent: str, record: str) -> None:
    """One agent takes one pallet slot: read, think a moment, write back (with or without lock)."""

    def update() -> None:
        free = int(client.get(record) or 0)
        time.sleep(random.uniform(0.005, 0.02))  # the agent "thinks" between read and write
        client.set(record, free - 1)

    if locks is None:
        update()
    else:
        with locks.hold([record], agent):
            update()
