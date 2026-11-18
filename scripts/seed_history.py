"""Load older helpdesk conversations into recall memory, each with its original (past) time."""

import json
import time

from sovereign_hq.core.settings import get_settings
from sovereign_hq.memory.recall import DAY, RecallMemory


def main() -> None:
    settings = get_settings()
    recall = RecallMemory(settings.redis_url, settings.recall_ttl_days)
    path = settings.data_dir / "seed" / "helpdesk_history.json"
    conversations = json.loads(path.read_text(encoding="utf-8"))
    now = time.time()
    saved = 0
    for conversation in conversations:
        start = now - conversation["days_ago"] * DAY
        for seq, (role, content) in enumerate(conversation["messages"], start=1):
            ts = start + seq * 60
            recall.save(conversation["user_id"], conversation["thread_id"], seq, role, content, ts)
            saved += 1
    print(f"Loaded {saved} helpdesk messages from {len(conversations)} conversations.")


if __name__ == "__main__":
    main()
