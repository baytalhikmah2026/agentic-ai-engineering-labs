"""Run traces: every step of an agent run saved as one JSON line, thoughts apart from actions."""

import json
from pathlib import Path
from typing import Any

from sovereign_hq.core.ids import new_id, now_iso


class TraceRecorder:
    """Receives the agent's events and appends them to reports/traces/<run_id>.jsonl."""

    def __init__(self, folder: Path, run_id: str | None = None) -> None:
        self.run_id = run_id or new_id("run")
        self.path = folder / f"{self.run_id}.jsonl"
        self.step = 0

    def __call__(self, kind: str, text: str) -> None:
        record: dict[str, Any] = {"ts": now_iso(), "run_id": self.run_id, "kind": kind}
        if kind == "model":
            self.step += 1
            step = json.loads(text)
            record |= {
                "step": self.step,
                "monologue": step["thought"],
                "action": step["action"],
                "action_input": step["action_input"],
                "final_answer": step["final_answer"],
            }
        else:
            record |= {"step": self.step, "text": text}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(record) + "\n")


def read_trace(path: Path) -> list[dict[str, Any]]:
    """Load all records of one trace file."""
    with path.open(encoding="utf-8") as file:
        return [json.loads(line) for line in file if line.strip()]
