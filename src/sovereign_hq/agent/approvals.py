"""The approval desk: frozen agent runs waiting for a human decision."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sovereign_hq.core.db import open_db
from sovereign_hq.core.ids import new_id, now_iso


@dataclass(frozen=True)
class Approval:
    """One request for a human decision, with everything needed to resume the agent."""

    approval_id: str
    created_at: str
    profile: str
    action: str
    action_input: dict[str, Any]
    messages: list[dict[str, str]]
    step: int
    status: str
    reason: str


class ApprovalStore:
    """Saves frozen runs in SQLite so they survive restarts and wait as long as needed."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def create(
        self,
        profile: str,
        action: str,
        action_input: dict[str, Any],
        messages: list[dict[str, str]],
        step: int,
    ) -> str:
        approval_id = new_id("apv")
        with open_db(self.path) as db:
            db.execute(
                "INSERT INTO approvals (approval_id, created_at, profile, action, action_input,"
                " messages, step) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    approval_id,
                    now_iso(),
                    profile,
                    action,
                    json.dumps(action_input),
                    json.dumps(messages),
                    step,
                ),
            )
        return approval_id

    def get(self, approval_id: str) -> Approval | None:
        with open_db(self.path) as db:
            row = db.execute(
                "SELECT * FROM approvals WHERE approval_id = ?", (approval_id,)
            ).fetchone()
        if row is None:
            return None
        return Approval(
            approval_id=row["approval_id"],
            created_at=row["created_at"],
            profile=row["profile"],
            action=row["action"],
            action_input=json.loads(row["action_input"]),
            messages=json.loads(row["messages"]),
            step=row["step"],
            status=row["status"],
            reason=row["reason"],
        )

    def pending(self) -> list[Approval]:
        with open_db(self.path) as db:
            ids = [
                row["approval_id"]
                for row in db.execute(
                    "SELECT approval_id FROM approvals WHERE status = 'pending' ORDER BY created_at"
                )
            ]
        return [approval for approval_id in ids if (approval := self.get(approval_id))]

    def decide(
        self,
        approval_id: str,
        approved: bool,
        reason: str = "",
        changes: dict[str, Any] | None = None,
    ) -> Approval:
        """Approve (optionally with changed inputs) or reject a pending request."""
        approval = self.get(approval_id)
        if approval is None:
            raise KeyError(f"No approval {approval_id}")
        if approval.status != "pending":
            raise ValueError(f"Approval {approval_id} is already {approval.status}")
        action_input = {**approval.action_input, **(changes or {})}
        with open_db(self.path) as db:
            db.execute(
                "UPDATE approvals SET status = ?, reason = ?, action_input = ?, decided_at = ?"
                " WHERE approval_id = ?",
                (
                    "approved" if approved else "rejected",
                    reason,
                    json.dumps(action_input),
                    now_iso(),
                    approval_id,
                ),
            )
        decided = self.get(approval_id)
        assert decided is not None
        return decided
