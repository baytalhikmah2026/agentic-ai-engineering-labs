"""Partitioned inference: private details stay inside the enclave; the model only sees placeholders.

Inspired by Secure Partitioned Decoding, where the privacy-sensitive part of LLM inference runs in
a TEE and the heavy, untrusted part runs outside.
"""

import re
from dataclasses import dataclass, field
from typing import Any

PATTERNS = {
    "EMAIL": r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+",
    "IBAN": r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?\b",
    "PHONE": r"\+\d{1,3}(?:[ -]?\d{2,4}){2,5}",
}
SYSTEM = (
    "You write short, friendly customer emails for Caravan Logistics. Words in square brackets, "
    "such as [CUSTOMER_1] or [EMAIL_1], stand for private details: copy them exactly as they are, "
    "never change or invent them."
)


class Redactor:
    """Runs inside the enclave: swaps private details for placeholders, and back again."""

    def __init__(self, customers: list[str]) -> None:
        self.patterns = dict(PATTERNS)
        if customers:
            names = sorted(customers, key=len, reverse=True)
            self.patterns["CUSTOMER"] = "|".join(re.escape(name) for name in names)

    def redact(self, text: str) -> tuple[str, dict[str, str]]:
        mapping: dict[str, str] = {}
        for kind, pattern in self.patterns.items():

            def swap(match: re.Match[str], kind: str = kind) -> str:
                value = match.group(0)
                for placeholder, original in mapping.items():
                    if original == value:
                        return placeholder
                count = sum(1 for key in mapping if key.startswith(f"[{kind}_")) + 1
                placeholder = f"[{kind}_{count}]"
                mapping[placeholder] = value
                return placeholder

            text = re.sub(pattern, swap, text)
        return text, mapping

    @staticmethod
    def restore(text: str, mapping: dict[str, str]) -> str:
        for placeholder, original in mapping.items():
            text = text.replace(placeholder, original)
        return text


@dataclass
class PartitionedAnswer:
    answer: str
    private_items: int
    crossed: list[str] = field(default_factory=list)  # everything that left the enclave


class PartitionedInference:
    """Enclave part (redact, restore) around an untrusted model call (the heavy part)."""

    def __init__(self, llm: Any, redactor: Redactor) -> None:
        self.llm = llm
        self.redactor = redactor

    def ask(self, request: str) -> PartitionedAnswer:
        redacted, mapping = self.redactor.redact(request)
        messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": redacted}]
        reply = self.llm.chat(messages).text
        answer = self.redactor.restore(reply, mapping)
        return PartitionedAnswer(answer, len(mapping), crossed=[redacted, reply])
