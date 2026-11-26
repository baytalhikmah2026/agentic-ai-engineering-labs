"""The cold-chain check partners run inside their enclave. Its SHA-256 is its identity.

Caravan publishes this file, so anyone can compute its measurement and know which code a
partner's attested result came from. Change one character and the measurement changes.
"""

LOW_CELSIUS, HIGH_CELSIUS = 2.0, 8.0  # medicines like insulin travel between 2 and 8 °C
MAX_MINUTES_OUTSIDE = 30  # our contract allows one short excursion, no more


def check_readings(readings: list[dict]) -> dict:
    """Summarize a trip's temperature log: lowest, highest, minutes outside 2-8 °C, verdict."""
    temperatures = [reading["celsius"] for reading in readings]
    outside = [t for t in temperatures if not LOW_CELSIUS <= t <= HIGH_CELSIUS]
    step = readings[1]["minute"] - readings[0]["minute"] if len(readings) > 1 else 0
    minutes_outside = len(outside) * step
    return {
        "readings": len(readings),
        "min_celsius": min(temperatures),
        "max_celsius": max(temperatures),
        "minutes_outside": minutes_outside,
        "compliant": minutes_outside <= MAX_MINUTES_OUTSIDE,
    }
