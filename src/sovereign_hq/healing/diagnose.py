"""Automated diagnosis: from a failed trace to a root cause and a written post-mortem.

The failing step is rarely the cause. A tool crashes because an earlier call quietly returned
nothing, slowly. So we collect the evidence first (slow or failed spans that happened before the
failure, the environment, the machine's state), and only then ask the model to connect the dots.
"""

import os
import platform
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

import numpy as np
from pydantic import BaseModel, Field

from sovereign_hq.llm.structured import generate_structured

PACKAGES = ("pydantic", "ollama", "mcp", "httpx", "opentelemetry-sdk", "scikit-learn")
SLOW_FACTOR = 3.0  # a span is "slow" when it takes 3x the median of spans with the same name
DIAGNOSER_SYSTEM = (
    "You are the on-call engineer at Caravan Logistics. You get a failed step and the earlier "
    "steps of the same trace that were slow or failed. Decide which step most likely caused the "
    "failure, explain the chain of events in plain words, and suggest up to three fixes."
)


class RootCause(BaseModel):
    title: str = Field(min_length=5, max_length=80)
    root_cause_span: str
    explanation: str = Field(max_length=500)
    confidence: float = Field(ge=0, le=1)
    fixes: list[str] = Field(max_length=3)


@dataclass(frozen=True)
class Suspect:
    name: str
    start_ms: float
    duration_ms: float
    why: str


@dataclass
class Diagnosis:
    failed: dict[str, Any]
    suspects: list[Suspect]
    cause: RootCause
    decided_by: str  # "model" or "rules"
    verified: bool  # the named cause is one of the spans we showed


def environment_snapshot() -> dict[str, Any]:
    """Python, operating system, key package versions and the SHQ_ settings set (names only)."""
    packages = {}
    for name in PACKAGES:
        try:
            packages[name] = version(name)
        except PackageNotFoundError:
            packages[name] = "not installed"
    settings = sorted(key for key in os.environ if key.startswith("SHQ_"))
    return {
        "python": platform.python_version(),
        "system": f"{platform.system()} {platform.release()}",
        "packages": packages,
        "shq_settings_set": settings,  # names only: values may be secrets
    }


def system_state(folder: Path = Path(".")) -> dict[str, Any]:
    """CPU count, load (where the system reports it), free memory (Linux) and free disk space."""
    load = os.getloadavg()[0] if hasattr(os, "getloadavg") else None
    memory = None
    meminfo = Path("/proc/meminfo")
    if meminfo.exists():
        for line in meminfo.read_text(encoding="utf-8").splitlines():
            if line.startswith("MemAvailable:"):
                memory = round(int(line.split()[1]) / 1024 / 1024, 1)
    return {
        "cpus": os.cpu_count(),
        "load_1min": round(load, 2) if load is not None else None,
        "memory_free_gb": memory,
        "disk_free_gb": round(shutil.disk_usage(folder).free / 1024**3, 1),
    }


def latency_table(spans: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    """Per span name: how many, median and 95th percentile duration, and errors."""
    names = sorted({span["name"] for span in spans})
    table = {}
    for name in names:
        same = [span for span in spans if span["name"] == name]
        durations = [span["duration_ms"] for span in same]
        table[name] = {
            "count": len(same),
            "p50_ms": round(float(np.percentile(durations, 50)), 1),
            "p95_ms": round(float(np.percentile(durations, 95)), 1),
            "errors": sum(1 for span in same if span["status"] == "ERROR"),
        }
    return table


def failed_span(spans: list[dict[str, Any]]) -> dict[str, Any]:
    """The first span to end in an error: the innermost failure, not the parents around it."""
    for span in sorted(spans, key=lambda span: span["end"]):
        if span["status"] == "ERROR":
            return span
    raise ValueError("this trace has no failed span")


def find_suspects(spans: list[dict[str, Any]], failed: dict[str, Any]) -> list[Suspect]:
    """Earlier spans of the same trace that failed, or were much slower than usual.

    Spans still running when the failure happened (its parents) are not suspects.
    """
    first = min(span["start"] for span in spans)
    medians = {
        name: float(np.median([s["duration_ms"] for s in spans if s["name"] == name]))
        for name in {span["name"] for span in spans}
    }
    suspects = []
    for span in sorted(spans, key=lambda span: span["start"]):
        if span["start"] >= failed["start"] or span["end"] >= failed["end"]:
            continue
        if span["trace_id"] != failed["trace_id"]:
            continue
        why = ""
        if span["status"] == "ERROR":
            why = "failed earlier"
        elif span["duration_ms"] > SLOW_FACTOR * medians[span["name"]]:
            why = f"{span['duration_ms'] / medians[span['name']]:.0f}x slower than usual"
        if why:
            start_ms = (span["start"] - first) / 1_000_000
            suspects.append(Suspect(span["name"], start_ms, span["duration_ms"], why))
    return suspects


def diagnose(llm: Any | None, spans: list[dict[str, Any]]) -> Diagnosis:
    """Evidence first, then the model connects it; without a model, the earliest suspect."""
    failed = failed_span(spans)
    suspects = find_suspects(spans, failed)
    names = {failed["name"]} | {suspect.name for suspect in suspects}
    error = failed["attributes"].get("exception.message", "no message")
    if llm is None:
        first = suspects[0].name if suspects else failed["name"]
        cause = RootCause(
            title=f"{failed['name']} failed after {first}",
            root_cause_span=first,
            explanation=f"The earliest suspicious step before the failure was {first}.",
            confidence=0.3,
            fixes=[],
        )
        return Diagnosis(failed, suspects, cause, "rules", True)
    evidence = "\n".join(
        f"- {s.name} at {s.start_ms:.0f} ms, took {s.duration_ms:.0f} ms: {s.why}" for s in suspects
    )
    question = (
        f"Failed step: {failed['name']} with error: {error}\n"
        f"Attributes: {failed['attributes']}\n"
        f"Earlier slow or failed steps:\n{evidence or '- none'}\n"
        "Which step caused the failure?"
    )
    messages = [
        {"role": "system", "content": DIAGNOSER_SYSTEM},
        {"role": "user", "content": question},
    ]
    cause = generate_structured(llm, messages, RootCause)
    return Diagnosis(failed, suspects, cause, "model", cause.root_cause_span in names)


def postmortem_markdown(
    diagnosis: Diagnosis, environment: dict[str, Any], state: dict[str, Any]
) -> str:
    """A post-mortem ready to paste into a GitHub issue or a chat channel."""
    cause = diagnosis.cause
    check = "" if diagnosis.verified else " (not one of the observed steps: check by hand)"
    lines = [
        f"# Post-mortem: {cause.title}",
        "",
        f"- **Failed step:** `{diagnosis.failed['name']}` "
        f"({diagnosis.failed['attributes'].get('exception.message', 'no message')})",
        f"- **Root cause:** `{cause.root_cause_span}`{check}",
        f"- **Decided by:** {diagnosis.decided_by}, confidence {cause.confidence:.0%}",
        "",
        "## What happened",
        "",
        cause.explanation,
        "",
        "## Evidence",
        "",
        "| Step | Started (ms) | Took (ms) | Why it's suspicious |",
        "|---|---|---|---|",
    ]
    lines += [
        f"| `{s.name}` | {s.start_ms:.0f} | {s.duration_ms:.0f} | {s.why} |"
        for s in diagnosis.suspects
    ] or ["| (none) | | | |"]
    lines += ["", "## Suggested fixes", ""]
    lines += [f"{number}. {fix}" for number, fix in enumerate(cause.fixes, start=1)] or ["(none)"]
    packages = ", ".join(f"{name} {ver}" for name, ver in environment["packages"].items())
    lines += [
        "",
        "## Environment",
        "",
        f"- Python {environment['python']} on {environment['system']}",
        f"- Packages: {packages}",
        f"- SHQ_ settings set: {', '.join(environment['shq_settings_set']) or 'none'}",
        f"- Machine: {state['cpus']} CPUs, load {state['load_1min']}, "
        f"free memory {state['memory_free_gb']} GB, free disk {state['disk_free_gb']} GB",
        "",
        f"_Written automatically on {datetime.now(UTC):%Y-%m-%d %H:%M} UTC. "
        "Review before sharing._",
    ]
    return "\n".join(lines) + "\n"


def sample_incident() -> list[dict[str, Any]]:
    """A recorded quote round that went wrong, in the same shape as our span files."""
    rows = [
        # (name, start ms, duration ms, status, attributes)
        ("agent.dana", 0, 9_400, "ERROR", {}),
        ("llm.chat", 10, 820, "UNSET", {}),
        ("tool.fx_rates", 840, 38, "UNSET", {"output.value": '{"USD": 1.08}'}),
        ("llm.chat", 890, 760, "UNSET", {}),
        ("tool.fx_rates", 1_660, 41, "UNSET", {"output.value": '{"USD": 1.08}'}),
        ("llm.chat", 1_710, 790, "UNSET", {}),
        ("tool.fx_rates", 2_510, 6_200, "UNSET", {"output.value": "{}"}),
        ("llm.chat", 8_720, 610, "UNSET", {}),
        (
            "tool.quote_shipment",
            9_340,
            12,
            "ERROR",
            {"exception.type": "KeyError", "exception.message": "'USD'"},
        ),
    ]
    spans = []
    for number, (name, start, duration, status, attributes) in enumerate(rows, start=1):
        spans.append(
            {
                "trace_id": "0000000000000000000000000000inc1",
                "span_id": f"{number:016x}",
                "parent_id": None if number == 1 else f"{1:016x}",
                "name": name,
                "start": start * 1_000_000,
                "end": (start + duration) * 1_000_000,
                "duration_ms": float(duration),
                "status": status,
                "attributes": attributes,
                "links": [],
            }
        )
    return spans
