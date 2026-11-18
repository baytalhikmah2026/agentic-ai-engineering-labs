"""Planner, builder, reviewer: three roles, strict inspection gates, and loops without the user."""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from sovereign_hq.llm.client import LLM
from sovereign_hq.llm.structured import generate_structured

MAX_NOTE_CHARS = 900


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    steps: list[str] = Field(min_length=2, max_length=5, description="what the note must cover")
    acceptance: list[str] = Field(
        min_length=2, max_length=5, description="checks the finished note must pass"
    )


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str = Field(min_length=40, description="the handover note")


class Verdict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    passed: bool
    failed_checks: list[str] = Field(description="the acceptance checks that failed")
    send_back_to: Literal["builder", "planner"] = Field(
        description="builder to fix the note, planner if the plan itself was wrong"
    )


class GateFailed(ValueError):
    """Work that may not pass to the next role."""


def inspect_plan(plan: Plan) -> None:
    """Gate 1: a plan needs concrete steps and checks."""
    if any(len(step.split()) < 3 for step in plan.steps):
        raise GateFailed("Every step needs at least three words.")


def inspect_draft(draft: Draft, shipment_id: str) -> None:
    """Gate 2: the note must name the shipment and stay short."""
    if shipment_id not in draft.note:
        raise GateFailed(f"The note must mention {shipment_id}.")
    if len(draft.note) > MAX_NOTE_CHARS:
        raise GateFailed(f"The note is longer than {MAX_NOTE_CHARS} characters.")


@dataclass
class TriadResult:
    note: str
    passed: bool
    cycles: int
    history: list[str] = field(default_factory=list)


class Triad:
    """Plan, build, review; the reviewer can send work back to the builder or the planner."""

    def __init__(
        self,
        llm: LLM,
        max_cycles: int = 3,
        on_event: Callable[[str, str], None] | None = None,
    ) -> None:
        self.llm = llm
        self.max_cycles = max_cycles
        self.on_event = on_event or (lambda kind, text: None)

    def ask[M: BaseModel](self, role: str, prompt: str, schema: type[M]) -> M:
        messages = [{"role": "system", "content": role}, {"role": "user", "content": prompt}]
        return generate_structured(self.llm, messages, schema)

    def plan(self, request: str, facts: dict, problem: str = "") -> Plan:
        role = "You are the planner. You split a writing job into steps and acceptance checks."
        prompt = f"Job: {request}\nFacts:\n{json.dumps(facts, indent=2)}"
        if problem:
            prompt += f"\nYour last plan did not work out: {problem}"
        return self.ask(role, prompt + "\nReply with JSON: steps, acceptance.", Plan)

    def build(self, plan: Plan, facts: dict, problem: str = "") -> Draft:
        """The builder sees the steps and the facts, never the reviewer's acceptance checks."""
        role = "You are the builder. You write exactly what the steps ask, using only the facts."
        steps = "\n".join(f"{n}. {step}" for n, step in enumerate(plan.steps, start=1))
        prompt = f"Steps:\n{steps}\nFacts:\n{json.dumps(facts, indent=2)}"
        if problem:
            prompt += f"\nFix this in your new version: {problem}"
        return self.ask(role, prompt + "\nReply with JSON: note.", Draft)

    def review(self, plan: Plan, draft: Draft) -> Verdict:
        role = "You are the reviewer. You check a note strictly against the acceptance checks."
        checks = "\n".join(f"- {check}" for check in plan.acceptance)
        prompt = (
            f"Acceptance checks:\n{checks}\nNote:\n{draft.note}\n"
            "Reply with JSON: passed, failed_checks, send_back_to."
        )
        return self.ask(role, prompt, Verdict)

    def run(self, request: str, facts: dict, shipment_id: str) -> TriadResult:
        history: list[str] = []
        plan_problem = build_problem = ""
        plan: Plan | None = None
        draft = Draft(note=f"No note could be written for {shipment_id}.")
        for cycle in range(1, self.max_cycles + 1):
            if plan is None:
                plan = self.plan(request, facts, plan_problem)
                try:
                    inspect_plan(plan)
                except GateFailed as gate:
                    history.append(f"cycle {cycle}: plan stopped at gate 1: {gate}")
                    plan_problem, plan = str(gate), None
                    continue
                self.on_event("planner", "\n".join(plan.steps))
            draft = self.build(plan, facts, build_problem)
            try:
                inspect_draft(draft, shipment_id)
            except GateFailed as gate:
                history.append(f"cycle {cycle}: note stopped at gate 2: {gate}")
                build_problem = str(gate)
                continue
            self.on_event("builder", draft.note)
            verdict = self.review(plan, draft)
            if verdict.passed:
                history.append(f"cycle {cycle}: review passed")
                return TriadResult(draft.note, True, cycle, history)
            problem = "; ".join(verdict.failed_checks) or "the reviewer gave no reason"
            target = verdict.send_back_to
            history.append(f"cycle {cycle}: review sent it to the {target}: {problem}")
            self.on_event("reviewer", f"back to the {verdict.send_back_to}: {problem}")
            if verdict.send_back_to == "planner":
                plan, plan_problem, build_problem = None, problem, ""
            else:
                build_problem = problem
        return TriadResult(draft.note, False, self.max_cycles, history)
