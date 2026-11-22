"""The pull-request bot: turn a bug report into a checked fix that a person reviews.

It picks the files that matter for the report, asks the model for whole new versions of the
code and its tests, writes them in a separate Git worktree (your own folder is never touched),
runs ruff and pytest there, sends any failure back for one more try, and only then offers the
change as a draft pull request.
"""

import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from sovereign_hq.llm.structured import generate_structured

ALLOWED = ("src/sovereign_hq/", "tests/")
MAX_FILE_CHARS = 20_000
STOPWORDS = {"this", "that", "with", "when", "from", "have", "into", "make", "should", "test"}
BOT_SYSTEM = (
    "You are a careful Python engineer on the Sovereign HQ project. Fix the reported bug with the "
    "smallest change. Return the complete new content of every file you change, including at "
    "least one test under tests/ that fails before your fix and passes after it. Keep the "
    "existing style: type hints, double quotes, lines of at most 100 characters."
)


class FileChange(BaseModel):
    path: str
    content: str


class ChangeSet(BaseModel):
    title: str = Field(min_length=5, max_length=72)
    body: str = Field(max_length=2000)
    changes: list[FileChange] = Field(min_length=1, max_length=4)


@dataclass(frozen=True)
class CheckResult:
    ok: bool
    output: str


@dataclass
class BotResult:
    ok: bool
    changeset: ChangeSet | None
    rounds: list[CheckResult] = field(default_factory=list)


def python_files(root: Path) -> list[str]:
    """The project's source and test files, as paths relative to the project folder."""
    found = []
    for folder in ("src", "tests"):
        found += [path.relative_to(root).as_posix() for path in (root / folder).rglob("*.py")]
    return sorted(found)


def words(text: str) -> set[str]:
    return {word for word in re.findall(r"[a-z_]{4,}", text.lower()) if word not in STOPWORDS}


def rank_files(issue: str, root: Path, top: int = 4) -> list[str]:
    """The files that share the most words with the report; a match in the path counts triple."""
    wanted = words(issue)
    scored = []
    for path in python_files(root):
        content = words((root / path).read_text(encoding="utf-8"))
        score = 3 * len(wanted & words(path)) + len(wanted & content)
        if score:
            scored.append((score, path))
    return [path for _, path in sorted(scored, key=lambda item: (-item[0], item[1]))[:top]]


def validate(changeset: ChangeSet) -> list[str]:
    """Only project code and tests, no climbing out of the folder, and a test in every fix."""
    problems = []
    for change in changeset.changes:
        if ".." in change.path or not change.path.startswith(ALLOWED):
            problems.append(f"{change.path}: only files under src/sovereign_hq/ or tests/")
        if len(change.content) > MAX_FILE_CHARS:
            problems.append(f"{change.path}: longer than {MAX_FILE_CHARS} characters")
    if not any(change.path.startswith("tests/") for change in changeset.changes):
        problems.append("no test: every fix needs a test under tests/")
    return problems


def run_checks(worktree: Path, changed: list[str]) -> CheckResult:
    """ruff on the changed files, then the whole test suite, inside the worktree."""
    commands = [["uv", "run", "ruff", "check", *changed], ["uv", "run", "pytest", "-q"]]
    for command in commands:
        done = subprocess.run(command, cwd=worktree, capture_output=True, text=True, timeout=900)
        if done.returncode != 0:
            tail = (done.stdout + done.stderr).strip().splitlines()[-40:]
            return CheckResult(False, f"$ {' '.join(command)}\n" + "\n".join(tail))
    return CheckResult(True, "ruff and pytest passed")


def reset_worktree(worktree: Path) -> None:
    """Throw away the previous round's edits before writing the next ones."""
    subprocess.run(["git", "reset", "-q", "--hard"], cwd=worktree, check=True)
    subprocess.run(["git", "clean", "-q", "-fd"], cwd=worktree, check=True)


class PRBot:
    def __init__(
        self,
        llm: Any,
        root: Path,
        checker: Callable[[Path, list[str]], CheckResult] = run_checks,
        reset: Callable[[Path], None] = reset_worktree,
        max_rounds: int = 2,
    ) -> None:
        self.llm = llm
        self.root = root
        self.checker = checker
        self.reset = reset
        self.max_rounds = max_rounds

    def context(self, issue: str) -> str:
        """The relevant files, each with its path, so the model sees real code."""
        parts = []
        for path in rank_files(issue, self.root):
            text = (self.root / path).read_text(encoding="utf-8")[:4000]
            parts.append(f"### {path}\n```python\n{text}\n```")
        return "\n\n".join(parts)

    def propose(self, issue: str, feedback: str = "") -> ChangeSet:
        question = f"Bug report:\n{issue}\n\nRelevant files:\n{self.context(issue)}\n"
        if feedback:
            question += f"\nYour previous attempt failed these checks:\n{feedback}\nFix it.\n"
        messages = [
            {"role": "system", "content": BOT_SYSTEM},
            {"role": "user", "content": question},
        ]
        return generate_structured(self.llm, messages, ChangeSet)

    def fix(self, issue: str, worktree: Path) -> BotResult:
        """Propose, write, check; failures go back to the model, at most `max_rounds` times."""
        result = BotResult(False, None)
        feedback = ""
        for _ in range(self.max_rounds):
            changeset = self.propose(issue, feedback)
            result.changeset = changeset
            problems = validate(changeset)
            if problems:
                check = CheckResult(False, "; ".join(problems))
            else:
                self.reset(worktree)
                for change in changeset.changes:
                    target = worktree / change.path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(change.content.rstrip("\n") + "\n", encoding="utf-8")
                changed = [change.path for change in changeset.changes]
                check = self.checker(worktree, changed)
            result.rounds.append(check)
            if check.ok:
                result.ok = True
                return result
            feedback = check.output
        return result
