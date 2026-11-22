"""The PR bot: relevant files first, only safe paths, and a failed round goes back for a retry."""

from pathlib import Path

from helpers import FakeLLM

from sovereign_hq.healing.prbot import (
    ChangeSet,
    CheckResult,
    FileChange,
    PRBot,
    rank_files,
    validate,
)

ISSUE = "The invoice job crashes on lower-case currency codes in healing/jobs.py. Add a test."
JOBS = "src/sovereign_hq/healing/jobs.py"


def project(root: Path) -> Path:
    files = {
        JOBS: 'def invoice_totals(state):\n    return state["rates"][row["currency"]]\n',
        "src/sovereign_hq/memory/graph.py": "def build_graph():\n    return None\n",
        "tests/test_graph.py": "def test_graph():\n    assert True\n",
    }
    for path, content in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(content, encoding="utf-8")
    return root


def change(path: str) -> dict:
    return {"path": path, "content": "x = 1\n"}


def test_the_context_engine_finds_the_job_and_unsafe_changes_are_refused(tmp_path):
    assert rank_files(ISSUE, project(tmp_path))[0] == JOBS
    unsafe = ChangeSet(
        title="Write everywhere",
        body="",
        changes=[FileChange(path="../secrets.md", content="x"), FileChange(path=JOBS, content="x")],
    )
    problems = validate(unsafe)
    assert problems[0].startswith("../secrets.md") and problems[-1].startswith("no test")


def test_a_failed_check_goes_back_to_the_model_and_the_second_try_passes(tmp_path):
    root = project(tmp_path / "repo")
    worktree = tmp_path / "worktree"
    replies = [
        {"title": "Fix currency case", "body": "First try", "changes": [change(JOBS)]},
        {
            "title": "Fix currency case",
            "body": "Second try",
            "changes": [change(JOBS), change("tests/test_jobs.py")],
        },
    ]
    llm = FakeLLM(replies)
    seen = []

    def checker(path: Path, changed: list[str]) -> CheckResult:
        seen.append(changed)
        return CheckResult(True, "ruff and pytest passed")

    bot = PRBot(llm, root, checker=checker, reset=lambda path: None)
    result = bot.fix(ISSUE, worktree)
    assert result.ok and len(result.rounds) == 2
    assert result.rounds[0].output.startswith("no test")  # round 1 was refused before any check
    assert "Your previous attempt failed" in llm.calls[1][-1]["content"]
    assert seen == [[JOBS, "tests/test_jobs.py"]]  # only the valid round reached ruff and pytest
    assert (worktree / "tests/test_jobs.py").read_text(encoding="utf-8") == "x = 1\n"
