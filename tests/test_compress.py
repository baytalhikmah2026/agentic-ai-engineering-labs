"""Contextual compression: goal facts and rules stay, filler goes."""

from sovereign_hq.memory.compress import compress

TEXT = (
    "Polar Trucks is a Polish carrier. It has a nice blue logo. "
    "Its trucks are very modern and really clean. "
    "Never load chilled salmon next to frozen fish. "
    "CAR-04 carries SHP-1011 to Hamburg at 0 to 4 degrees."
)


def test_compression_keeps_goal_facts_and_rules():
    result = compress(TEXT, goal="Which carrier takes SHP-1011, at what temperature?", ratio=0.5)
    assert result.text == (
        "Never load chilled salmon next to frozen fish. "
        "CAR-04 carries SHP-1011 to Hamburg at 0 to 4 degrees."
    )
    assert result.after_tokens < result.before_tokens


def test_always_keeps_the_best_sentence():
    result = compress("SHP-1003 needs cooling. Nothing else matters here.", "SHP-1003", 0.1)
    assert result.text == "SHP-1003 needs cooling."
