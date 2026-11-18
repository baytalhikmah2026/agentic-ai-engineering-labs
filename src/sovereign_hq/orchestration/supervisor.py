"""The supervisor pattern: one agent routes work to specialists, checks it, and asks for redos."""

from collections.abc import Callable
from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict, Field, model_validator

from sovereign_hq.llm.client import LLM
from sovereign_hq.llm.structured import generate_structured

Worker = Callable[[str], str]  # a task in, the worker's answer out


class Delegation(BaseModel):
    """The supervisor's next move: hand a task to one worker, or give the final answer."""

    model_config = ConfigDict(extra="forbid")

    thought: str = Field(min_length=1, description="why this is the next move")
    worker: str | None = Field(description="worker name, or null when giving the final answer")
    task: str = Field(description="clear instruction for the worker, or '' when finished")
    final_answer: str | None = Field(description="answer for the user, or null while delegating")

    @model_validator(mode="after")
    def one_move(self) -> "Delegation":
        if (self.worker is None) == (self.final_answer is None):
            raise ValueError("give either a worker with a task or a final_answer")
        return self


class Review(BaseModel):
    """The supervisor's verdict on one piece of work."""

    model_config = ConfigDict(extra="forbid")

    accept: bool = Field(description="true if the work fully does the task")
    feedback: str = Field(description="what must be fixed, or '' when accepted")


@dataclass
class Handoff:
    """One task's round trip: what was asked, what came back, after how many tries."""

    worker: str
    task: str
    result: str
    attempts: int
    accepted: bool


@dataclass
class SupervisorResult:
    answer: str
    handoffs: list[Handoff] = field(default_factory=list)


class Supervisor:
    """Central command: routes tasks, hands over only the context a worker needs, demands redos."""

    def __init__(
        self,
        llm: LLM,
        workers: dict[str, tuple[str, Worker]],
        max_rounds: int = 4,
        max_redos: int = 2,
        on_event: Callable[[str, str], None] | None = None,
    ) -> None:
        self.llm = llm
        self.workers = workers  # name -> (what the worker is good at, the worker)
        self.max_rounds = max_rounds
        self.max_redos = max_redos
        self.on_event = on_event or (lambda kind, text: None)

    def system_prompt(self) -> str:
        team = "\n".join(f"- {name}: {skill}" for name, (skill, _) in self.workers.items())
        return (
            "You are the supervisor of the Caravan Logistics operations team. You never do the "
            "work yourself: you split the request into tasks, give each task to the right worker, "
            "check every result, and finish with one answer for the user.\n"
            f"Workers:\n{team}\n"
            "Reply with JSON: thought, worker, task, final_answer."
        )

    def log(self, request: str, handoffs: list[Handoff]) -> str:
        """The supervisor's view: the request plus every accepted or failed handoff so far."""
        lines = [f"User request: {request}", "Work so far:"]
        lines += [
            f"- {h.worker} ({'accepted' if h.accepted else 'NOT accepted'}): {h.result}"
            for h in handoffs
        ] or ["- nothing yet"]
        return "\n".join(lines)

    def brief(self, task: str, handoffs: list[Handoff]) -> str:
        """State handoff: the worker gets its task and the accepted results, nothing else."""
        facts = [f"- from {h.worker}: {h.result}" for h in handoffs if h.accepted]
        if not facts:
            return task
        return task + "\nFacts from your colleagues:\n" + "\n".join(facts)

    def review(self, task: str, result: str) -> Review:
        messages = [
            {"role": "system", "content": "You check a worker's result against its task."},
            {
                "role": "user",
                "content": f"Task: {task}\nResult: {result}\n"
                "Accept only if the result fully does the task with concrete IDs and facts. "
                "Reply with JSON: accept, feedback.",
            },
        ]
        return generate_structured(self.llm, messages, Review)

    def delegate(self, name: str, task: str, handoffs: list[Handoff]) -> Handoff:
        """Give a task to one worker; send it back with feedback until accepted or out of redos."""
        _, worker = self.workers[name]
        instruction = self.brief(task, handoffs)
        for attempt in range(1, self.max_redos + 2):
            self.on_event("handoff", f"to {name} (try {attempt}): {instruction}")
            result = worker(instruction)
            verdict = self.review(task, result)
            outcome = "accepted" if verdict.accept else "redo"
            self.on_event("review", f"{outcome}: {verdict.feedback}")
            if verdict.accept:
                return Handoff(name, task, result, attempt, accepted=True)
            instruction = (
                f"{self.brief(task, handoffs)}\nYour last answer was sent back.\n"
                f"Your last answer: {result}\nWhat to fix: {verdict.feedback}"
            )
        return Handoff(name, task, result, self.max_redos + 1, accepted=False)

    def run(self, request: str) -> SupervisorResult:
        handoffs: list[Handoff] = []
        for _ in range(self.max_rounds):
            messages = [
                {"role": "system", "content": self.system_prompt()},
                {"role": "user", "content": self.log(request, handoffs)},
            ]
            move = generate_structured(self.llm, messages, Delegation)
            self.on_event("supervisor", move.thought)
            if move.final_answer is not None:
                return SupervisorResult(move.final_answer, handoffs)
            if move.worker not in self.workers:
                handoffs.append(Handoff(move.worker, move.task, "No such worker.", 0, False))
                continue
            handoffs.append(self.delegate(move.worker, move.task, handoffs))
        summary = self.log(request, handoffs)
        return SupervisorResult(f"Stopped after {self.max_rounds} rounds.\n{summary}", handoffs)
