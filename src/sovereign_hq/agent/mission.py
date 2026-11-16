"""Missions: multi-step jobs written as numbered instructions for an agent."""

DISPATCH_MISSION = """Dispatch mission for shipment {shipment_id}:
1. Look up the shipment.
2. Find the carriers that can take it (cooled transport if the cargo must stay cold).
3. Choose the carrier with the best on-time record and book it.
4. Report the booking and the estimated cost, or explain why it could not be booked."""


def dispatch_mission(shipment_id: str) -> str:
    """The full instruction for one autonomous dispatch run."""
    return DISPATCH_MISSION.format(shipment_id=shipment_id)
