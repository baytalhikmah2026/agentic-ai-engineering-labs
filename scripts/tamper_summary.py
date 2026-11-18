"""Drift simulator: bends one number in a thread's latest summary, the way a bad summary would."""

import json
import re
import sys

from sovereign_hq.core.db import open_db
from sovereign_hq.core.settings import get_settings


def bump(match: re.Match[str]) -> str:
    return str(int(match.group()) + 1)


def main(thread_id: str) -> None:
    with open_db(get_settings().state_db) as db:
        row = db.execute(
            "SELECT summary_id, facts FROM summaries WHERE thread_id = ?"
            " ORDER BY version DESC LIMIT 1",
            (thread_id,),
        ).fetchone()
        if row is None:
            print(f"Thread {thread_id} has no summary yet.")
            return
        facts = json.loads(row["facts"])
        for fact in facts:
            changed = re.sub(r"\d+", bump, fact["claim"], count=1)
            if changed != fact["claim"]:
                print(f"Before: {fact['claim']}")
                print(f"After:  {changed}")
                fact["claim"] = changed
                db.execute(
                    "UPDATE summaries SET facts = ? WHERE summary_id = ?",
                    (json.dumps(facts), row["summary_id"]),
                )
                return
        print("No fact with a number to bend.")


if __name__ == "__main__":
    main(sys.argv[1])
