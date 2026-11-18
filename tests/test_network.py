"""The adaptive network: bidding, direct handoffs between peers, and gossip."""

import random

from sovereign_hq.orchestration.network import Network, Peer, make_tracker


def test_best_bidder_takes_the_task_and_hands_part_of_it_on():
    seen = []

    def dana(task: str) -> str:
        seen.append(task)
        return "CAR-05 chosen.\nHANDOFF customs_clerk: list the papers for SHP-1010 to TN"

    def omar(task: str) -> str:
        seen.append(task)
        return "Commercial invoice, certificate of origin."

    peers = [
        Peer("dispatcher", ["carrier", "price"], dana),
        Peer("customs_clerk", ["customs", "papers"], omar),
    ]
    steps = Network(peers).submit("Choose a carrier for SHP-1010", key="SHP-1010")
    assert [step.peer for step in steps] == ["dispatcher", "customs_clerk"]
    assert steps[0].bids == {"dispatcher": 1.0, "customs_clerk": 0.0}
    assert seen[1].startswith("list the papers for SHP-1010 to TN")
    assert peers[0].knowledge["SHP-1010:dispatcher"].value == "CAR-05 chosen."


def test_busy_peers_bid_less_and_gossip_spreads_knowledge():
    busy = Peer("dispatcher", ["carrier"], lambda task: "", capacity=2, load=1)
    assert busy.bid("a carrier please") == 0.5
    tracker = make_tracker({"SHP-1001": {"status": "in_transit", "eta": "2026-11-20"}})
    assert tracker("Where is SHP-1001?") == "SHP-1001: in_transit, ETA 2026-11-20"
    a, b, c = (Peer(name, [], lambda task: "") for name in ("a", "b", "c"))
    a.learn("SHP-1010:a", "CAR-05")
    network = Network([a, b, c])
    assert network.gossip(random.Random(7)) == 1
    assert c.knowledge["SHP-1010:a"] == a.knowledge["SHP-1010:a"]


def test_gossip_keeps_the_newest_version():
    a, b = Peer("a", [], lambda task: ""), Peer("b", [], lambda task: "")
    a.learn("SHP-1010:dispatcher", "CAR-05")
    a.learn("SHP-1010:dispatcher", "CAR-04")
    b.learn("SHP-1010:dispatcher", "CAR-05")
    Network([a, b]).gossip(random.Random(1))
    assert b.knowledge["SHP-1010:dispatcher"].value == "CAR-04"
