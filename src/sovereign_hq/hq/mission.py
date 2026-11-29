"""The capstone: a 12-hour Rotterdam-to-Dubai insulin mission on a simulated clock.

Each stage reuses modules from the course. Stages are generators: every `yield` is one
simulated minute and a short status. The supervisor does FDIR: it Detects faults (a stage that
fails, stalls on the same status, or runs over its time budget), Isolates the faulty
component so it's never used again, and Recovers with a fallback, or stops the mission.
"""

from collections.abc import Callable, Generator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import yaml
from pydantic import ValidationError

from sovereign_hq.commerce.models import INTENT_MANDATE_DATA_KEY, IntentMandate
from sovereign_hq.commerce.signing import party_key, public_part, sign
from sovereign_hq.commerce.signing import verify as verify_mandate
from sovereign_hq.core.settings import Settings
from sovereign_hq.federation.keys import agent_key
from sovereign_hq.sovereign.guardrails import AuditLog, Event, audit, load_manifest
from sovereign_hq.sovereign.identity import (
    MandateGate,
    SecureElement,
    issue_credential,
    new_request,
    present,
    verify_presentation,
    wallet_key,
)
from sovereign_hq.sovereign.physical import (
    Command,
    EdgeController,
    Limits,
    Mode,
    PhysicalState,
    ReeferSim,
    decide,
    from_raw,
)
from sovereign_hq.sovereign.residency import RegionalKeyVault, admit, load_residency
from sovereign_hq.trust.attestation import TrustPolicy, Verifier, make_quote
from sovereign_hq.trust.enclave import Enclave
from sovereign_hq.trust.gpu import SimulatedGPU
from sovereign_hq.trust.hardware import SimulatedCPU
from sovereign_hq.trust.partition import Redactor

WORKLOAD = Path(__file__).resolve().parents[1] / "trust" / "workload.py"
PERSON = Path("agents/identity/layla-haddad.yaml")
PRICES_CENTS = {"delta-cold": 185_000, "gulf-reefer": 214_000}
COLD_CHAIN_MINUTES = 700
FAULTS = ("deadlock", "overcurrent")


@dataclass
class StageResult:
    ok: bool
    note: str


Stage = Generator[str, None, StageResult]


@dataclass
class Step:
    name: str
    component: str
    start: Callable[[], Stage]
    recover: Callable[[], Stage] | None = None  # the fallback, used after isolation
    budget: int = 30  # simulated minutes before a timeout
    stall: int = 5  # the same status this many times in a row means no progress


class SimClock:
    """Simulated time: one tick is one minute, however fast the computer runs."""

    def __init__(self, start: datetime) -> None:
        self.start, self.minutes = start, 0

    def tick(self) -> None:
        self.minutes += 1

    def now(self) -> datetime:
        return self.start + timedelta(minutes=self.minutes)


class Supervisor:
    """FDIR: detect, isolate, recover. Every decision goes on the timeline."""

    def __init__(self, clock: SimClock) -> None:
        self.clock = clock
        self.timeline: list[tuple[str, str, str]] = []
        self.isolated: list[str] = []

    def note(self, stage: str, text: str) -> None:
        self.timeline.append((self.clock.now().strftime("%H:%M"), stage, text))

    def watch(self, stage: Stage, budget: int, stall: int) -> tuple[str, StageResult]:
        last, repeats, used = None, 0, 0
        while True:
            try:
                status = next(stage)
            except StopIteration as finished:
                return ("done" if finished.value.ok else "failed"), finished.value
            self.clock.tick()
            used += 1
            repeats = repeats + 1 if status == last else 1
            last = status
            if repeats >= stall:
                stage.close()
                return "stalled", StageResult(False, f"no progress: '{status}' {repeats} times")
            if used > budget:
                stage.close()
                return "timeout", StageResult(False, f"over its budget of {budget} minutes")

    def run(self, steps: list[Step]) -> bool:
        for step in steps:
            self.note(step.name, "started")
            outcome, result = self.watch(step.start(), step.budget, step.stall)
            if result.ok:
                self.note(step.name, result.note)
                continue
            self.note(step.name, f"FAULT DETECTED ({outcome}): {result.note}")
            self.isolated.append(step.component)
            self.note(step.name, f"ISOLATED {step.component}")
            if step.recover is None:
                self.note(step.name, "no fallback: mission stopped")
                return False
            outcome, result = self.watch(step.recover(), step.budget, step.stall)
            if not result.ok:
                self.note(step.name, f"recovery failed ({outcome}): {result.note}")
                return False
            self.note(step.name, f"RECOVERED: {result.note}")
        return True


@dataclass
class Mission:
    settings: Settings
    folder: Path  # this mission's own keys and logs
    faults: set[str] = field(default_factory=set)
    policy: Callable[[PhysicalState], Mode] = decide
    clock: SimClock = field(default_factory=lambda: SimClock(datetime(2026, 12, 1, 6, 0)))
    mandate: dict = field(default_factory=dict)
    carrier: str = ""
    spend_cents: int = 0
    temperature: float = 6.0  # the reefer was pre-cooled at the depot
    remaining: int = COLD_CHAIN_MINUTES
    in_band: int = 0
    events: list[Event] = field(default_factory=list)

    def attest(self) -> Stage:
        """Heterogeneous TEE cluster: a CPU enclave and a GPU, attested together (Labs 42-49)."""
        trust = self.folder / "trust"
        cpu, gpu = SimulatedCPU(trust), SimulatedGPU(trust)
        enclave = Enclave(cpu, "pricing", WORKLOAD)
        verifier = Verifier(
            TrustPolicy(
                trusted_platforms=[cpu.platform_key()],
                allowed_measurements={"pricing": [enclave.measurement]},
                trusted_gpus=[gpu.gpu_key()],
            )
        )
        nonce = verifier.challenge()
        yield "challenge sent to the CPU enclave and the GPU"
        evidence = gpu.evidence(nonce)
        verdict = verifier.verify_composite(make_quote(enclave, nonce, evidence.digest()), evidence)
        yield "composite evidence received"
        return StageResult(verdict.ok, f"CPU + {gpu.gpu_model} GPU: {'; '.join(verdict.reasons)}")

    def partitioned(self) -> Stage:
        """Secure partitioned decoding: private details never leave the enclave (Lab 48)."""
        redactor = Redactor(["Nordwind Pharma"])
        safe, mapping = redactor.redact("Write the handover note for Nordwind Pharma on SHP-1001")
        yield "prefill inside the enclave"
        leaked = any(original in safe for original in mapping.values())
        return StageResult(not leaked, f"the decoder saw: {safe}")

    def residency(self) -> Stage:
        """Personal data stays in the EU; partners outside send only operational data (Lab 92)."""
        policy = load_residency(self.settings.residency_file)
        vault = RegionalKeyVault(self.folder / "keys", policy.home_region)
        sealed = vault.seal("personal", "Nordwind Pharma receiving desk, +31 10 555 0142")
        yield f"customer contact sealed in {sealed['region']}"
        envelope = {"sender": "gulf-reefer", "origin_region": "me-central", "body": {}}
        admit(policy, {**envelope, "data_class": "operational"})
        yield "Gulf Reefer's operational data admitted"
        try:
            admit(policy, {**envelope, "data_class": "personal"})
        except ValidationError:
            return StageResult(True, "personal data from outside the EU refused at the door")
        return StageResult(False, "personal data from me-central was admitted")

    def identity(self) -> Stage:
        """The agent shows who it acts for and its mandate (Lab 93)."""
        person = yaml.safe_load(PERSON.read_text(encoding="utf-8"))
        element = SecureElement(self.folder / "identity" / "secure-element.jwk.json")
        issuer = wallet_key(self.folder / "identity" / "issuer.jwk.json")
        credential = issue_credential(
            issuer, person["issuer"], element.public_jwk(), person["visible"], person["selective"]
        )
        yield "agent-twin credential issued"
        request = new_request("caravan-hq-gate", ["role", "mandate"], "capstone booking")
        seen = verify_presentation(present(credential, request, element), issuer, request)
        self.mandate = seen["mandate"]
        max_eur = self.mandate["max_eur"]
        return StageResult(True, f"acting for the {seen['role']}, mandate up to {max_eur} EUR")

    def commerce(self, merchant: str) -> Stage:
        """AP2: Layla's intent mandate, checked by the carrier, booked within the mandate."""
        expiry = (self.clock.now() + timedelta(hours=24)).isoformat(timespec="seconds")
        mandate = IntentMandate(
            natural_language_description="Cold-chain transport of insulin pens SHP-1001",
            merchants=[merchant],
            intent_expiry=expiry,
        )
        key = party_key(self.folder / "commerce", "layla")
        token = sign(mandate, key, "layla", INTENT_MANDATE_DATA_KEY)
        yield "intent mandate signed by Layla"
        while "deadlock" in self.faults and merchant == "delta-cold":
            yield f"waiting for {merchant}'s cart"  # the carrier's agent never answers
        verify_mandate(token, public_part(key), IntentMandate, INTENT_MANDATE_DATA_KEY)
        yield f"{merchant} verified the intent mandate"
        price = PRICES_CENTS[merchant]
        gate = MandateGate(self.mandate)
        refusal = gate.check("book_carrier", price / 100, self.clock.now().date())
        if refusal:
            return StageResult(False, refusal)
        self.carrier, self.spend_cents = merchant, price
        when = self.clock.now().isoformat(timespec="minutes")
        self.events.append(Event(at=when, kind="spend", amount=price, detail=merchant))
        return StageResult(True, f"booked {merchant} for {price / 100:.2f} EUR")

    def cold_chain(self, unit: str, fault_at: int | None) -> Stage:
        """The reefer agent and the edge controller keep the insulin at 2-8 °C (Labs 97-98)."""
        sim = ReeferSim(unit, seed=len(unit) + self.clock.minutes, start_c=self.temperature)
        edge = EdgeController(Limits())
        while self.remaining > 0:
            overcurrent = fault_at is not None and sim.minute + 1 >= fault_at
            state = from_raw(sim.step(edge.mode, overcurrent=overcurrent))
            self.temperature, self.remaining = state.temperature_c, self.remaining - 1
            self.in_band += 2 <= state.temperature_c <= 8
            when = self.clock.now().isoformat(timespec="minutes")
            if self.clock.minutes % 30 == 0:
                reading = Event(at=when, kind="temperature", value=state.temperature_c, detail=unit)
                self.events.append(reading)
            edge.interlock(state)
            if edge.tripped:
                return StageResult(False, f"{unit} tripped: overcurrent, compressor locked off")
            wanted = self.policy(state)
            if wanted != edge.mode:
                order = Command(unit=unit, compressor=wanted, issued_by="reefer-agent", reason="")
                if edge.apply(order, state.minute).accepted:
                    self.events.append(Event(at=when, kind="compressor_switch", detail=unit))
            yield f"{unit} minute {state.minute}: {state.temperature_c:.1f} °C, {edge.mode}"
        share = self.in_band / COLD_CHAIN_MINUTES
        return StageResult(True, f"insulin in 2-8 °C for {share:.1%} of the trip, on {unit}")

    def guard(self) -> Stage:
        """The board's deterministic audit of the whole mission, into a signed log (Lab 99)."""
        findings = audit(self.events, load_manifest(self.settings.compliance_file))
        log = AuditLog(self.folder / "audit.jsonl")
        key = agent_key(self.folder, "auditor")
        for finding in findings:
            log.append(finding.rule, finding.detail, "flagged for the board", key)
        log.append("mission", f"{len(self.events)} events audited", "closed", key)
        yield "audit written"
        problems = log.verify(key.public_key())
        redlines = [finding for finding in findings if finding.redline]
        ok = not problems and not redlines
        return StageResult(ok, f"{len(findings)} findings, signed log of {len(log.entries())}")

    def steps(self) -> list[Step]:
        fault_at = 300 if "overcurrent" in self.faults else None
        return [
            Step("attest", "tee-cluster", self.attest),
            Step("partitioned-decoding", "enclave:pricing", self.partitioned),
            Step("residency", "residency-guard", self.residency),
            Step("identity", "agent-twin", self.identity),
            Step(
                "commerce",
                "merchant:delta-cold",
                lambda: self.commerce("delta-cold"),
                recover=lambda: self.commerce("gulf-reefer"),
            ),
            Step(
                "cold-chain",
                "reefer:RF-07",
                lambda: self.cold_chain("RF-07", fault_at),
                recover=lambda: self.cold_chain("RF-08", None),
                budget=COLD_CHAIN_MINUTES + 10,
            ),
            Step("guardrails", "auditor", self.guard),
        ]


def run_mission(mission: Mission) -> tuple[bool, Supervisor]:
    supervisor = Supervisor(mission.clock)
    return supervisor.run(mission.steps()), supervisor


def report(mission: Mission, supervisor: Supervisor, success: bool) -> str:
    """The mission report in Markdown, for the board and the customer."""
    start = mission.clock.start.strftime("%Y-%m-%d %H:%M")
    lines = [
        "# Capstone mission report: SHP-1001, Rotterdam to Dubai",
        "",
        f"- Simulated window: {start} for {mission.clock.minutes} minutes",
        f"- Result: {'completed' if success else 'stopped'}",
        f"- Carrier: {mission.carrier or 'none'} ({mission.spend_cents / 100:.2f} EUR)",
        f"- Insulin in 2-8 °C: {mission.in_band / COLD_CHAIN_MINUTES:.1%} of the cold chain",
        f"- Isolated components: {', '.join(supervisor.isolated) or 'none'}",
        "",
        "| Time | Stage | Event |",
        "|---|---|---|",
    ]
    lines += [f"| {time} | {stage} | {text} |" for time, stage, text in supervisor.timeline]
    return "\n".join(lines) + "\n"
