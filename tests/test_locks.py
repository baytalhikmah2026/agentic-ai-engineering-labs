"""Locks: no lost updates with 12 agents, own unlock only, timeouts and the watchdog."""

import threading
import time

import pytest

from sovereign_hq.orchestration.locks import PREFIX, LockManager, LockTimeout, book_slots


class FakeRedis:
    """Just enough of Redis for the lock manager, safe to use from many threads."""

    def __init__(self) -> None:
        self.data: dict[str, str] = {}
        self.expiry: dict[str, int | None] = {}
        self.mutex = threading.Lock()

    def set(self, key, value, nx=False, px=None):
        with self.mutex:
            if nx and key in self.data:
                return None
            self.data[key], self.expiry[key] = str(value), px
            return True

    def get(self, key):
        return self.data.get(key)

    def delete(self, key):
        with self.mutex:
            self.data.pop(key, None)
            self.expiry.pop(key, None)

    def pttl(self, key):
        if key not in self.data:
            return -2
        return -1 if self.expiry[key] is None else self.expiry[key]

    def scan_iter(self, pattern):
        return [key for key in list(self.data) if key.startswith(pattern.rstrip("*"))]

    def register_script(self, lua):
        def run(keys, args):
            with self.mutex:
                if self.data.get(keys[0]) == args[0]:
                    del self.data[keys[0]]
                    return 1
                return 0

        return run


def test_twelve_agents_lose_no_update_and_opposite_orders_do_not_deadlock():
    client = FakeRedis()
    locks = LockManager(client)
    client.set("shq:capacity:CAR-04", 40)
    record = "shq:capacity:CAR-04"
    agents = [
        threading.Thread(target=book_slots, args=(client, locks, f"agent-{n}", record))
        for n in range(12)
    ]
    for agent in agents:
        agent.start()
    for agent in agents:
        agent.join()
    assert client.get("shq:capacity:CAR-04") == "28"

    finished = []

    def both(order):
        with locks.hold(order, "agent"):
            time.sleep(0.05)  # hold the first lock a moment, as real work would
            finished.append(order)

    pair = [threading.Thread(target=both, args=(o,)) for o in (["a", "b"], ["b", "a"])]
    for thread in pair:
        thread.start()
    for thread in pair:
        thread.join(timeout=5)
    assert len(finished) == 2


def test_own_unlock_only_timeouts_and_the_watchdog():
    client = FakeRedis()
    locks = LockManager(client)
    token = locks.acquire("SHP-1003", "dana")
    assert token is not None
    assert locks.release("SHP-1003", "omar:12345678") is False
    with pytest.raises(LockTimeout):
        with locks.hold(["SHP-1003"], "omar", timeout_s=0.1):
            pass
    assert locks.release("SHP-1003", token) is True
    client.set(PREFIX + "forgotten", "old-agent")
    assert locks.watchdog() == [f"{PREFIX}forgotten: abandoned (no expiry), removed"]
