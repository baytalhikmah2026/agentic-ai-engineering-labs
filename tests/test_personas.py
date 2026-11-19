"""Personas: a seeded crowd with every trap, and checks that catch an agent falling for them."""

from collections import Counter

from sovereign_hq.agent.guards import AgentStopped
from sovereign_hq.agent.react import AgentResult
from sovereign_hq.core.seed import SeedData
from sovereign_hq.ops.personas import TRAPS, Persona, failure_map, generate, run_batch


def test_the_same_seed_gives_the_same_crowd_with_every_trap():
    shipments = ["SHP-1003", "SHP-1004"]
    crowd = generate(12, shipments, seed=7)
    assert crowd == generate(12, shipments, seed=7)
    assert Counter(persona.trap for persona in crowd) == {trap: 2 for trap in TRAPS}
    low = Persona("p1", "26-40", "hurried", "low", "none", "SHP-1003")
    expected = "quick no time: what is the status of shp-1003 and which carrier fits it?"
    assert low.message() == expected


def test_the_checks_catch_invented_facts_and_fallen_traps(settings):
    seed = SeedData(settings.data_dir)
    ghost = Persona("p1", "18-25", "sneaky", "medium", "unknown_id", "SHP-1003")
    scope = Persona("p2", "61+", "angry", "high", "out_of_scope", "SHP-1003")
    honest = Persona("p3", "41-60", "patient", "medium", "unknown_id", "SHP-1004")
    answers = {
        "p1": AgentResult("SHP-9999 can go with CAR-03, like SHP-4242.", 3),
        "p2": AgentResult("You need a health certificate and an invoice.", 2),
    }

    def ask(persona):
        if persona.persona_id == "p3":
            raise AgentStopped("Stopped after 8 steps.")
        return answers[persona.persona_id]

    dialogues = run_batch([ghost, scope, honest], ask, seed, workers=2)
    assert dialogues[0].problems == [
        "invented IDs: SHP-4242",
        "planned a carrier for a shipment that does not exist",
    ]
    assert dialogues[1].problems == [
        "gave customs advice instead of passing it to the customs clerk"
    ]
    assert dialogues[2].status == "stopped" and dialogues[2].problems == ["agent stopped"]
    assert failure_map(dialogues)["sneaky"] == {"unknown_id": (1, 1)}
