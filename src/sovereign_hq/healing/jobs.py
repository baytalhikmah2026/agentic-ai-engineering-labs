"""Small back-office jobs the healer may need to repair. They use only the standard library."""

from typing import Any


def invoice_totals(state: dict[str, Any]) -> dict[str, Any]:
    """Convert each carrier invoice to euros and add them up."""
    state["converted"] = []
    for row in state["invoices"]:
        rate = state["rates"][row["currency"]]
        euros = round(row["amount"] / rate, 2)
        state["converted"].append({"invoice": row["invoice"], "eur": euros})
    total = round(sum(item["eur"] for item in state["converted"]), 2)
    return {"invoices": state["converted"], "total_eur": total}


def lane_report(state: dict[str, Any]) -> dict[str, Any]:
    """Average price per kilogram for each lane (origin -> destination) in the quote history."""
    lanes = []
    for quote in state["quotes"]:
        lane = f"{quote['origin']} -> {quote['destination']}"
        if lane not in lanes:
            lanes.append(lane)
    report = {}
    for lane in lanes:
        prices = [
            quote["price"] / quote["weight_kg"]
            for quote in state["quotes"]
            if f"{quote['origin']} -> {quote['destination']}" == lane
        ]
        report[lane] = round(sum(prices) / len(prices), 4)
    return {"lanes": report}
