"""A locked-down Docker sandbox for trying code we don't trust yet.

The code runs in a throwaway container with no network, a read-only file system, a small memory
and process limit, no Linux capabilities and an unprivileged user. It receives the job's state as
JSON on stdin and must define the function named in the request, which returns a JSON-able dict.
"""

import json
import subprocess
import uuid
from dataclasses import dataclass
from typing import Any

IMAGE = "python:3.13.18-slim-trixie"
RESULT_MARK = "@@result@@"
RUNNER = f"""
import json, sys
request = json.loads(sys.stdin.read())
namespace = {{}}
# Postponed annotations: type hints such as dict[str, Any] are kept as text, never looked up.
exec("from __future__ import annotations\\n" + request["code"], namespace)
output = namespace[request["entry"]](request["state"])
print("{RESULT_MARK}" + json.dumps(output))
"""


@dataclass(frozen=True)
class SandboxResult:
    ok: bool
    output: dict[str, Any] | None
    error: str  # the traceback (or the reason) when ok is False


class DockerSandbox:
    """Runs one piece of Python in a fresh, network-less container and returns its result."""

    def __init__(self, image: str = IMAGE, timeout: float = 30.0, memory: str = "256m") -> None:
        self.image = image
        self.timeout = timeout
        self.memory = memory

    def command(self, name: str) -> list[str]:
        return [
            "docker", "run", "--rm", "-i", "--name", name,
            "--network", "none",
            "--read-only",
            "--memory", self.memory,
            "--cpus", "1",
            "--pids-limit", "64",
            "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges",
            "--user", "65534:65534",
            self.image, "python", "-I", "-c", RUNNER,
        ]  # fmt: skip

    def run(self, code: str, entry: str, state: dict[str, Any]) -> SandboxResult:
        name = f"shq-sandbox-{uuid.uuid4().hex[:8]}"
        request = json.dumps({"code": code, "entry": entry, "state": state})
        try:
            done = subprocess.run(
                self.command(name),
                input=request,
                capture_output=True,
                text=True,
                timeout=self.timeout,
            )
        except subprocess.TimeoutExpired:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True)
            return SandboxResult(False, None, f"TimeoutError: no result after {self.timeout} s")
        for line in done.stdout.splitlines():
            if line.startswith(RESULT_MARK):
                return SandboxResult(True, json.loads(line[len(RESULT_MARK) :]), "")
        return SandboxResult(False, None, done.stderr.strip() or "no result printed")
