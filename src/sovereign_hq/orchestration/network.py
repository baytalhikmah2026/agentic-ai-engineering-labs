"""The adaptive network: peers bid for tasks, hand work to each other, and gossip what they know."""

import random
import re
from collections.abc import Callable
from dataclasses import dataclass, field

from sovereign_hq.orchestration.supervisor import Worker

HANDOFF = re.compile(r"^HANDOFF (\w+): (.+)$", re.MULTILINE)
MAX_HOPS = 3


@dataclass(frozen=True)
class Fact:
    """One piece of shared knowledge; a higher version wins when peers compare notes."""

    value: str
    version: int
    origin: str


@dataclass
class Peer:
    name: str
    skills: list[str]
    worker: Worker
    capacity: int = 2
    load: int = 0
    knowledge: dict[str, Fact] = field(default_factory=dict)

    def bid(self, task: str) -> float:
        """How well this peer fits the task: matching skills, discounted by how busy it is."""
        if self.load >= self.capacity:
            return 0.0
        words = task.lower()
        matches = sum(1 for skill in self.skills if skill in words)
        return round(matches * (1 - self.load / self.capacity), 2)

    def learn(self, key: str, value: str) -> None:
        current = self.knowledge.get(key)
        version = current.version + 1 if current else 1
        self.knowledge[key] = Fact(value, version, self.name)


@dataclass
class Step:
    peer: str
    task: str
    answer: str
    bids: dict[str, float]


class Network:
    """No boss: the best bidder takes a task, and any peer may pass a part on directly."""

    def __init__(self, peers: list[Peer], on_event: Callable[[str, str], None] | None = None):
        self.peers = {peer.name: peer for peer in peers}
        self.on_event = on_event or (lambda kind, text: None)

    def instruction(self, peer: Peer, task: str) -> str:
        others = ", ".join(name for name in self.peers if name != peer.name)
        return (
            f"{task}\nIf part of this belongs to a colleague ({others}), do your part, then end "
            "with one line: HANDOFF <name>: <what they should do>"
        )

    def submit(self, task: str, key: str) -> list[Step]:
        """Run a task through the network; the answers are remembered under `key`."""
        steps: list[Step] = []
        bids = {name: peer.bid(task) for name, peer in self.peers.items()}
        target = max(sorted(bids), key=lambda name: bids[name])
        if bids[target] == 0:
            raise RuntimeError("No peer bid for this task; nobody has the skills or the time.")
        for _ in range(MAX_HOPS):
            peer = self.peers[target]
            self.on_event("bid", f"{peer.name} takes it (bids: {bids})")
            peer.load += 1
            try:
                answer = peer.worker(self.instruction(peer, task))
            finally:
                peer.load -= 1
            steps.append(Step(peer.name, task, answer, bids))
            peer.learn(f"{key}:{peer.name}", HANDOFF.sub("", answer).strip())
            handoff = HANDOFF.search(answer)
            if handoff is None or handoff.group(1) not in self.peers:
                break
            target, task = handoff.group(1), handoff.group(2)
            bids = {target: self.peers[target].bid(task)}
            self.on_event("handoff", f"{peer.name} hands over to {target}: {task}")
        return steps

    def converged(self) -> bool:
        views = [peer.knowledge for peer in self.peers.values()]
        return all(view == views[0] for view in views)

    def gossip(self, rng: random.Random, max_rounds: int = 10) -> int:
        """Each round, every peer compares notes with one random peer; returns rounds needed."""
        for round_number in range(1, max_rounds + 1):
            for peer in self.peers.values():
                partner = self.peers[rng.choice([n for n in self.peers if n != peer.name])]
                for key in set(peer.knowledge) | set(partner.knowledge):
                    mine, theirs = peer.knowledge.get(key), partner.knowledge.get(key)
                    newest = max((f for f in (mine, theirs) if f), key=lambda f: f.version)
                    peer.knowledge[key] = partner.knowledge[key] = newest
            if self.converged():
                return round_number
        return max_rounds


def make_tracker(shipments: dict[str, dict[str, str]]) -> Worker:
    """A peer without a model: says where shipments are, straight from the records."""

    def track(task: str) -> str:
        lines = []
        for shipment_id in dict.fromkeys(re.findall(r"SHP-\d{4}", task)):
            row = shipments.get(shipment_id)
            if row is None:
                lines.append(f"{shipment_id}: unknown shipment")
            else:
                lines.append(f"{shipment_id}: {row['status']}, ETA {row['eta'] or 'not set'}")
        return "\n".join(lines) or "Name a shipment ID, such as SHP-1001."

    return track
