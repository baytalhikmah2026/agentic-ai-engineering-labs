"""Dataset curation: production failures become clean, private-data-free regression cases.

The interceptor collects failed simulation dialogues (Lab 64) and failed judge verdicts (Lab 63).
Every text is masked with the Lab 48 redactor, a model rewrites the messy record into a tidy test
case, and a fingerprint keeps the same failure from entering the dataset twice.
"""

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from sovereign_hq.llm.structured import generate_structured
from sovereign_hq.trust.partition import Redactor

CURATOR_SYSTEM = (
    "You turn a failed conversation of a logistics AI agent into one regression test case. "
    "Keep placeholders such as [CUSTOMER_1] exactly as they are. Describe the behaviour the "
    "agent should have shown, not the answer it gave."
)


class RegressionCase(BaseModel):
    user_message: str = Field(min_length=5, max_length=600)
    expected_behaviour: str = Field(min_length=10, max_length=400)
    must_not: list[str] = Field(max_length=5)
    tags: list[str] = Field(min_length=1, max_length=5)


@dataclass(frozen=True)
class Failure:
    source: str
    message: str
    answer: str
    problems: list[str]


def intercept(sim_dir: Path, evals_dir: Path) -> list[Failure]:
    """Collect every failed dialogue and every run the judge failed."""
    failures = []
    for path in sorted(sim_dir.glob("sim-*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if row["problems"]:
                failures.append(Failure(path.name, row["message"], row["answer"], row["problems"]))
    for path in sorted(evals_dir.glob("*.json")):
        for run in json.loads(path.read_text(encoding="utf-8"))["runs"]:
            if not run["passed"]:
                scores = run["scores"].items()
                low = [f"low {name} ({score})" for name, score in scores if score < 3]
                problems = [f"judge overall {run['overall']}", *low]
                failures.append(Failure(path.name, run["question"], run["answer"], problems))
    return failures


def mask(failure: Failure, redactor: Redactor) -> Failure:
    """Replace customer names, e-mails, IBANs and phone numbers with placeholders, for good."""
    message, _ = redactor.redact(failure.message)
    answer, _ = redactor.redact(failure.answer)
    return Failure(failure.source, message, answer, failure.problems)


def fingerprint(failure: Failure) -> str:
    """The same message with the same problems is the same failure, however often it happens."""
    text = re.sub(r"\s+", " ", failure.message.lower()).strip() + "|" + "|".join(failure.problems)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def synthesize(llm: Any, failure: Failure) -> RegressionCase:
    """Let the model clean the messy record into a tidy test case."""
    record = (
        f"USER MESSAGE:\n{failure.message}\n\nAGENT ANSWER:\n{failure.answer}\n\n"
        "WHAT WENT WRONG:\n- " + "\n- ".join(failure.problems)
    )
    messages = [
        {"role": "system", "content": CURATOR_SYSTEM},
        {"role": "user", "content": record},
    ]
    return generate_structured(llm, messages, RegressionCase)


def known_ids(dataset: Path) -> set[str]:
    if not dataset.exists():
        return set()
    lines = dataset.read_text(encoding="utf-8").splitlines()
    return {json.loads(line)["id"] for line in lines if line}


def curate(
    failures: list[Failure], redactor: Redactor, llm: Any, dataset: Path
) -> tuple[int, int]:
    """Mask, deduplicate, synthesize and append. Returns (added, duplicates skipped)."""
    seen = known_ids(dataset)
    added = skipped = 0
    dataset.parent.mkdir(parents=True, exist_ok=True)
    for failure in failures:
        masked = mask(failure, redactor)
        case_id = fingerprint(masked)
        if case_id in seen:
            skipped += 1
            continue
        case = synthesize(llm, masked)
        row = {"id": case_id, "source": masked.source, "problems": masked.problems}
        row |= case.model_dump()
        with dataset.open("a", encoding="utf-8") as file:
            file.write(json.dumps(row) + "\n")
        seen.add(case_id)
        added += 1
    return added, skipped
