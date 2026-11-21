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
