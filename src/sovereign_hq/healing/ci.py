"""Self-healing CI: read failed GitHub Actions logs, tell code bugs from infrastructure flaws.

Code bugs (a failing test, a lint error, the quality gate) need a person. Infrastructure flaws
(a full disk, a network blip, a runner that vanished) are worth one automatic re-run. A retry
gate stops the agent from re-running forever: a limit per commit, and no second retry when the
same failure comes back, because then it isn't a blip.
"""

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import httpx
from github import Auth, Github
from pydantic import BaseModel, Field

from sovereign_hq.llm.structured import generate_structured

Verdict = Literal["code_bug", "infra_flaw", "unknown"]
TIMESTAMP = re.compile(r"^\d{4}-\d\d-\d\dT[\d:.]+Z ")
INFRA = [
    (re.compile(r"No space left on device"), "the runner's disk is full"),
    (re.compile(r"Could not resolve host|Temporary failure in name resolution"), "network (DNS)"),
    (re.compile(r"ETIMEDOUT|Connection timed out|Read timed out"), "network timeout"),
    (re.compile(r"\b50[234]\b.*(Bad Gateway|Service Unavailable|Gateway Timeout)"), "server error"),
    (re.compile(r"API rate limit exceeded"), "GitHub rate limit"),
    (re.compile(r"lost communication with the server|received a shutdown signal"), "runner lost"),
]
CODE = [
    (re.compile(r"Quality gate FAILED"), "the quality gate found worse answers"),
    (re.compile(r"^FAILED tests/|AssertionError"), "a test fails"),
    (re.compile(r"SyntaxError|IndentationError|ModuleNotFoundError"), "the code does not load"),
    (re.compile(r"lockfile .*needs to be updated"), "uv.lock is out of date"),
    (re.compile(r"Found \d+ errors?\."), "lint errors"),
]
CI_SYSTEM = (
    "You read the end of a failed GitHub Actions log. Decide if the cause is a code_bug (the "
    "project's code, tests or files must change) or an infra_flaw (the runner, network or an "
    "outside service failed; a re-run would likely pass), or unknown. Quote the deciding line."
)


class ModelVerdict(BaseModel):
    verdict: Verdict
    reason: str = Field(max_length=200)
    evidence: str = Field(max_length=300)


@dataclass(frozen=True)
class LogDiagnosis:
    verdict: str
    reason: str
    evidence: str  # the log line that decided it
    decided_by: str  # "rules" or "model"

    @property
    def signature(self) -> str:
        """A short fingerprint of the failure, to recognise it when it comes back."""
        cleaned = re.sub(r"\d+", "N", self.evidence)
        return hashlib.sha256(f"{self.verdict}:{cleaned}".encode()).hexdigest()[:12]


@dataclass(frozen=True)
class FailedJob:
    run_id: int
    run_attempt: int
    head_sha: str
    job_name: str
    url: str
    log: str


def clean_log(text: str, keep: int = 80) -> list[str]:
    """The last lines of a log, without GitHub's timestamps at the start of each line."""
    lines = [TIMESTAMP.sub("", line).rstrip() for line in text.splitlines()]
    return [line for line in lines if line][-keep:]


def classify_by_rules(lines: list[str]) -> LogDiagnosis | None:
    """Known signs, newest line first: the line closest to the failure decides."""
    for line in reversed(lines):
        for patterns, verdict in ((CODE, "code_bug"), (INFRA, "infra_flaw")):
            for pattern, reason in patterns:
                if pattern.search(line):
                    return LogDiagnosis(verdict, reason, line.strip()[:300], "rules")
    return None


def classify_log(text: str, llm: Any | None = None) -> LogDiagnosis:
    """Rules first; the model reads the last 40 lines only when no rule matches."""
    lines = clean_log(text)
    found = classify_by_rules(lines)
    if found is not None:
        return found
    if llm is None:
        last = lines[-1] if lines else ""
        return LogDiagnosis("unknown", "no known sign in the log", last, "rules")
    messages = [
        {"role": "system", "content": CI_SYSTEM},
        {"role": "user", "content": "\n".join(lines[-40:])},
    ]
    answer = generate_structured(llm, messages, ModelVerdict)
    return LogDiagnosis(answer.verdict, answer.reason, answer.evidence, "model")


class RetryGate:
    """Decides if a failed run may be re-run, and remembers what was already tried."""

    def __init__(self, path: Path, max_retries: int = 1) -> None:
        self.path = path
        self.max_retries = max_retries
        self.tried: dict[str, list[str]] = {}  # commit -> signatures already re-run
        if path.exists():
            self.tried = json.loads(path.read_text(encoding="utf-8"))

    def decide(self, job: FailedJob, diagnosis: LogDiagnosis) -> tuple[bool, str]:
        if diagnosis.verdict != "infra_flaw":
            return False, "needs a person: " + diagnosis.reason
        if job.run_attempt > self.max_retries:
            return False, f"already re-run {job.run_attempt - 1} time(s)"
        if diagnosis.signature in self.tried.get(job.head_sha, []):
            return False, "the same failure came back after a re-run: not a blip"
        return True, "worth one re-run: " + diagnosis.reason

    def record(self, job: FailedJob, diagnosis: LogDiagnosis) -> None:
        self.tried.setdefault(job.head_sha, []).append(diagnosis.signature)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.tried, indent=2), encoding="utf-8")


class GitHubCI:
    """Reads failed workflow runs of your own repository and re-runs their failed jobs."""

    def __init__(self, token: str, repo: str) -> None:
        self.repo = Github(auth=Auth.Token(token)).get_repo(repo)

    def failed_jobs(self, limit: int = 3) -> list[FailedJob]:
        jobs = []
        for run in self.repo.get_workflow_runs(status="failure")[:limit]:
            for job in run.jobs():
                if job.conclusion != "failure":
                    continue
                log = httpx.get(job.logs_url(), timeout=30, follow_redirects=True).text
                jobs.append(
                    FailedJob(run.id, run.run_attempt, run.head_sha, job.name, job.html_url, log)
                )
        return jobs

    def rerun(self, run_id: int) -> bool:
        return self.repo.get_workflow_run(run_id).rerun_failed_jobs()


def sample_jobs(folder: Path) -> list[FailedJob]:
    """Saved logs for practice without a repository: one job per .txt file."""
    jobs = []
    for number, path in enumerate(sorted(folder.glob("*.txt")), start=1):
        sha = hashlib.sha256(path.name.encode()).hexdigest()[:40]
        log = path.read_text(encoding="utf-8")
        jobs.append(FailedJob(1000 + number, 1, sha, path.stem, str(path), log))
    return jobs
