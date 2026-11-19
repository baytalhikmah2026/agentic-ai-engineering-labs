"""The code that runs inside the pricing enclave: Caravan's quote calculator.

The margin is a trade secret. It arrives sealed and is only ever opened in here.
"""


def quote_price(distance_km: float, pallets: int, margin: float) -> float:
    """Price of a road shipment in euros: a base cost per pallet-kilometre, plus the margin."""
    base = 0.11 * distance_km * pallets + 35.0
    return round(base * (1 + margin), 2)
