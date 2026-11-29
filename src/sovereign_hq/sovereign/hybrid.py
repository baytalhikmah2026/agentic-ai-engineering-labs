"""Hybrid models: sovereign requests stay on our own model, public ones may use cloud scale.

A pre-flight classifier tags each request PUBLIC or SOVEREIGN. A sanitizer swaps identifiers for
placeholders (kept locally, put back into the answer). If the cleaned request is PUBLIC, the big
cloud model may answer it; anything still sovereign (business secrets can't be scrubbed away)
goes to the small model on our own machine.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from openai import OpenAI

from sovereign_hq.sovereign.egress import EgressLog, EgressPolicy, KillSwitch

Label = Literal["PUBLIC", "SOVEREIGN"]

PATTERNS = {
    "SHIPMENT": re.compile(r"\bSHP-\d{4}\b"),
    "EMAIL": re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b"),
    "PHONE": re.compile(r"\+\d[\d ]{7,14}\d"),
    "IBAN": re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b"),
}
SECRETS = ("margin", "price", "contract", "invoice", "customs value")  # never leave, even scrubbed


@dataclass
class Classification:
    label: Label
    reasons: list[str]


def classify(text: str, customers: list[str]) -> Classification:
    """The pre-flight check: any identifier or known customer makes the request sovereign."""
    reasons = [kind.lower() for kind, pattern in PATTERNS.items() if pattern.search(text)]
    reasons += [f"customer {name}" for name in customers if name.lower() in text.lower()]
    reasons += [f"business secret: {word}" for word in SECRETS if word in text.lower()]
    return Classification("SOVEREIGN" if reasons else "PUBLIC", reasons)


@dataclass
class Sanitizer:
    """Swaps identifiers for placeholders and remembers them, so answers can be restored."""

    customers: list[str]
    mapping: dict[str, str] = field(default_factory=dict)

    def _placeholder(self, kind: str, value: str) -> str:
        for placeholder, original in self.mapping.items():
            if original == value:
                return placeholder
        count = sum(1 for p in self.mapping if p.startswith(f"<{kind}_")) + 1
        placeholder = f"<{kind}_{count}>"
        self.mapping[placeholder] = value
        return placeholder

    def scrub(self, text: str) -> str:
        for name in self.customers:
            pattern = re.compile(re.escape(name), re.IGNORECASE)
            text = pattern.sub(lambda m: self._placeholder("CUSTOMER", m.group(0)), text)
        for kind, pattern in PATTERNS.items():
            text = pattern.sub(lambda m, kind=kind: self._placeholder(kind, m.group(0)), text)
        return text

    def restore(self, text: str) -> str:
        for placeholder, original in self.mapping.items():
            text = text.replace(placeholder, original)
        return text


class CloudModel:
    """Any OpenAI-compatible endpoint. Every call is checked against the egress allow-list."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        policy: EgressPolicy,
        log: EgressLog,
        switch: KillSwitch,
    ) -> None:
        self.base_url, self.model = base_url, model
        self.policy, self.log, self.switch = policy, log, switch
        self.client = OpenAI(base_url=base_url, api_key=api_key, timeout=300, max_retries=1)

    def ask(self, text: str) -> str:
        if self.switch.engaged():
            self.log.record(self.base_url, False)
            raise PermissionError("the egress kill switch is on: no traffic leaves")
        allowed = self.policy.allows(self.base_url)
        self.log.record(self.base_url, allowed)
        if not allowed:
            raise PermissionError(f"egress to {self.base_url} is not allowed")
        reply = self.client.chat.completions.create(
            model=self.model, messages=[{"role": "user", "content": text}]
        )
        return reply.choices[0].message.content or ""


@dataclass
class Routed:
    target: Literal["cloud", "local"]
    label: Label
    reasons: list[str]
    sent: str
    answer: str


class HybridRouter:
    """Decide where each request may go, send it, and restore the answer."""

    def __init__(
        self,
        customers: list[str],
        local: Callable[[str], str],
        cloud: Callable[[str], str],
    ) -> None:
        self.customers, self.local, self.cloud = customers, local, cloud

    def route(self, prompt: str, sanitize: bool = True) -> Routed:
        first = classify(prompt, self.customers)
        if first.label == "PUBLIC":
            return Routed("cloud", "PUBLIC", [], prompt, self.cloud(prompt))
        if sanitize:
            sanitizer = Sanitizer(self.customers)
            cleaned = sanitizer.scrub(prompt)
            if classify(cleaned, self.customers).label == "PUBLIC":
                answer = sanitizer.restore(self.cloud(cleaned))
                return Routed("cloud", "SOVEREIGN", first.reasons, cleaned, answer)
        return Routed("local", "SOVEREIGN", first.reasons, prompt, self.local(prompt))
