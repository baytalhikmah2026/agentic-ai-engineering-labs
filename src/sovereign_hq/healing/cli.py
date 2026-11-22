"""`sovereign-hq heal ...`: the self-healing commands of Module 8."""

import json
import re
import subprocess
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated

import typer
from phoenix.otel import OpenInferenceSpanKindValues
from rich.console import Console
from rich.table import Table

from sovereign_hq.core.seed import SeedData
from sovereign_hq.core.settings import get_settings
from sovereign_hq.healing.breaker import (
    CircuitBreaker,
    FlakyCarrierAPI,
    SimClock,
    Transition,
    stale_quote,
)
from sovereign_hq.healing.ci import GitHubCI, RetryGate, classify_log, sample_jobs
from sovereign_hq.healing.classify import classify, load_contracts, load_events
from sovereign_hq.healing.diagnose import (
    diagnose,
    environment_snapshot,
    latency_table,
    postmortem_markdown,
    sample_incident,
    system_state,
)
from sovereign_hq.healing.evolve import (
    benchmark,
    cost_benefit,
    make_quotes,
    profile_hotspots,
    propose_rewrite,
    span_hotspots,
)
from sovereign_hq.healing.features import DeliveryLog, FeatureStore
from sovereign_hq.healing.heal import (
    Healer,
    HealingFailed,
    HealReport,
    function_source,
    self_healing,
)
from sovereign_hq.healing.jobs import invoice_totals, lane_report
from sovereign_hq.healing.pipeline import PipelineError, ingest, write_clean
from sovereign_hq.healing.prbot import PRBot
from sovereign_hq.healing.registry import (
    DeployFrozen,
    Registry,
    check_health,
    simulated_traffic,
    spans_since,
)
from sovereign_hq.healing.sandbox import DockerSandbox
from sovereign_hq.llm.client import LLM
from sovereign_hq.ops.costs import load_prices
from sovereign_hq.ops.tracing import TRACER_NAME, make_provider, read_spans, step_span

heal_app = typer.Typer(help="Self-healing: classify failures, repair them, roll back safely.")
console = Console()
CHAIN = OpenInferenceSpanKindValues.CHAIN.value


@heal_app.command("classify")
def heal_classify(
    file: Annotated[Path | None, typer.Option(help="JSON file with a list of failures")] = None,
    model: Annotated[bool, typer.Option(help="Ask the model about cases no rule knows")] = True,
    phoenix: Annotated[bool, typer.Option(help="Also send the spans to Phoenix")] = False,
) -> None:
    """Sort failures into classes and show which healing step each one goes to."""
    settings = get_settings()
    seed = SeedData(settings.data_dir)
    known_ids = set(seed.shipments) | set(seed.carriers)
    contracts = load_contracts(settings.contracts_dir)
    events = load_events(file or settings.failures_file)
    llm = LLM(settings) if model else None
    provider = make_provider(settings, phoenix=phoenix)
    tracer = provider.get_tracer(TRACER_NAME)
    diagnoses = []
    try:
        for event in events:
            with step_span(tracer, "heal.classify", CHAIN, event.message) as span:
                diagnosis = classify(event, contracts, known_ids, llm)
                span.set_attribute("shq.failure_id", event.id)
                span.set_attribute("shq.failure_class", diagnosis.failure_class)
                span.set_attribute("shq.route", diagnosis.route)
                span.set_attribute("shq.decided_by", diagnosis.decided_by)
            diagnoses.append(diagnosis)
    finally:
        provider.shutdown()  # sends the last spans before the program ends
    table = Table(title=f"{len(diagnoses)} failures classified")
    for column in ("ID", "Source", "Class", "By", "Healing step", "Reason"):
        table.add_column(column)
    for event, diagnosis in zip(events, diagnoses, strict=True):
        table.add_row(
            event.id,
            event.source,
            diagnosis.failure_class,
            diagnosis.decided_by,
            diagnosis.route,
            diagnosis.reason,
        )
    console.print(table)


def show_attempts(report: HealReport) -> None:
    """One row per try: the original run, then each patch the healer wrote."""
    table = Table(title=f"Try-heal-retry: {report.heals} heal(s)")
    for column in ("Try", "Result", "Healer's note", "Error (last line)"):
        table.add_column(column)
    for attempt in report.attempts:
        last_line = attempt.error.strip().splitlines()[-1] if attempt.error else ""
        result = "worked" if not attempt.error else "crashed"
        name = "original" if attempt.number == 0 else f"patch {attempt.number}"
        table.add_row(name, result, attempt.explanation, last_line)
    console.print(table)


@heal_app.command("job")
def heal_job(
    max_heals: Annotated[int | None, typer.Option(min=1, max=5, help="Patches to try")] = None,
) -> None:
    """Run the invoice job; if it crashes, a healer patches it and the sandbox tries the patch."""
    settings = get_settings()
    rates = json.loads((settings.data_dir / "seed" / "fx_rates.json").read_text(encoding="utf-8"))
    invoices = json.loads(settings.invoices_file.read_text(encoding="utf-8"))
    state = {"invoices": invoices, "rates": rates["rates"]}
    reports: list[HealReport] = []
    healing = self_healing(
        DockerSandbox().run,
        Healer(LLM(settings)),
        max_heals or settings.max_heals,
        on_heal=reports.append,
    )
    job = healing(invoice_totals)  # the same as writing @healing above the function
    try:
        result = job(state)
    except HealingFailed as error:
        show_attempts(error.report)
        console.print("[red]Still failing. The job goes to a human with the report above.[/]")
        raise typer.Exit(code=1) from error
    if reports:
        show_attempts(reports[0])
        left = len(state.get("converted", []))
        console.print(
            f"The crashed try left {left} half-finished row(s) in its state; "
            "every patch started from the saved copy instead."
        )
        console.print("[bold]The patch that worked:[/]")
        console.print(reports[0].attempts[-1].code, markup=False, highlight=False)
    table = Table(title="Invoices in euros")
    table.add_column("Invoice")
    table.add_column("EUR", justify="right")
    for row in result["invoices"]:
        table.add_row(row["invoice"], f"{row['eur']:.2f}")
    console.print(table)
    console.print(f"Total: {result['total_eur']:.2f} EUR")


@heal_app.command("breaker")
def heal_breaker(
    requests: Annotated[int, typer.Option(min=5, max=500, help="Requests, one per second")] = 40,
    outage_start: Annotated[float, typer.Option(help="Second the carrier API goes down")] = 8.0,
    outage_end: Annotated[float, typer.Option(help="Second the carrier API is back")] = 30.0,
    phoenix: Annotated[bool, typer.Option(help="Also send the spans to Phoenix")] = False,
) -> None:
    """Replay a carrier outage on a simulated clock and watch the circuit breaker trip and heal."""
    settings = get_settings()
    provider = make_provider(settings, phoenix=phoenix)
    tracer = provider.get_tracer(TRACER_NAME)
    clock = SimClock()

    def trace_change(change: Transition) -> None:
        with step_span(tracer, "heal.breaker", CHAIN, change.reason) as span:
            span.set_attribute("shq.breaker", change.breaker)
            span.set_attribute("shq.state_from", change.old)
            span.set_attribute("shq.state_to", change.new)
            span.set_attribute("shq.sim_second", change.at)

    api = FlakyCarrierAPI(clock, (outage_start, outage_end))
    breaker = CircuitBreaker("carrier_quote", clock=clock, on_change=trace_change)
    timeline = []
    try:
        for second in range(requests):
            before = api.calls
            quote = breaker.call(api.quote, "SHP-1001", fallback=stale_quote)
            if api.calls == before:
                outcome = "blocked → stale quote"
            elif quote["stale"]:
                outcome = "failed → stale quote"
            else:
                outcome = "ok"
            timeline.append((second, breaker.state, outcome))
            clock.advance(1.0)
    finally:
        provider.shutdown()  # sends the last spans before the program ends
    table = Table(title="Circuit breaker: carrier_quote")
    for column in ("Second", "State after", "Request"):
        table.add_column(column)
    for second, state, outcome in timeline:
        table.add_row(str(second), state, outcome)
    console.print(table)
    for change in breaker.transitions:
        console.print(f"t={change.at:g}s  {change.old} → {change.new}  ({change.reason})")
    failed = sum(1 for _, _, outcome in timeline if outcome.startswith("failed"))
    stale = sum(1 for _, _, outcome in timeline if outcome != "ok")
    down = sum(1 for second in range(requests) if outage_start <= second < outage_end)
    console.print(f"Calls that hit the broken API: {failed} (without the breaker: {down})")
    console.print(f"Requests answered with the stale quote: {stale} of {requests}")


@heal_app.command("ingest")
def heal_ingest(
    file: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="A partner rate sheet")],
    model: Annotated[bool, typer.Option(help="Ask the mapper agent about unknown columns")] = True,
) -> None:
    """Ingest a partner rate sheet: find the separator, map the columns, clean the values."""
    settings = get_settings()
    text = file.read_text(encoding="utf-8")
    try:
        report = ingest(text, LLM(settings) if model else None)
    except PipelineError as error:
        console.print(f"[red]Can't ingest {file.name}: {error}[/]")
        raise typer.Exit(code=1) from error
    names = {",": "comma", ";": "semicolon", "\t": "tab", "|": "pipe"}
    console.print(f"Separator: {names[report.delimiter]} (whatever the file name says)")
    columns = Table(title="Column mapping")
    for column in ("Target column", "File column", "Decided by"):
        columns.add_column(column)
    for target, source in report.mapping.items():
        columns.add_row(target, source, report.decided_by[target])
    console.print(columns)
    rows = Table(title=f"{len(report.rows)} clean row(s)")
    for column in ("carrier_id", "rate_eur_per_kg", "valid_from"):
        rows.add_column(column)
    for row in report.rows:
        rows.add_row(row["carrier_id"], f"{row['rate_eur_per_kg']:.2f}", row["valid_from"])
    console.print(rows)
    for line, reason in report.quarantine:
        console.print(f"[yellow]Quarantine, line {line}: {reason}[/]")
    target = settings.clean_dir / f"{file.stem}.csv"
    write_clean(target, report.rows)
    console.print(f"Clean file: {target}")


@heal_app.command("diagnose")
def heal_diagnose(
    trace_id: Annotated[str | None, typer.Option(help="Trace ID (default: newest)")] = None,
    sample: Annotated[bool, typer.Option(help="Use the recorded sample incident")] = False,
    model: Annotated[bool, typer.Option(help="Let the model connect the evidence")] = True,
) -> None:
    """Find the root cause of a failed trace and write a Markdown post-mortem."""
    settings = get_settings()
    spans = sample_incident() if sample else read_spans(settings.spans_dir, trace_id)
    if not any(span["status"] == "ERROR" for span in spans):
        console.print("This trace has no failed step. Try `--sample` to see a recorded incident.")
        return
    table = Table(title="Latency by step")
    for column in ("Step", "Count", "p50 ms", "p95 ms", "Errors"):
        table.add_column(column)
    for name, row in latency_table(spans).items():
        table.add_row(
            name, str(row["count"]), f"{row['p50_ms']:g}", f"{row['p95_ms']:g}", str(row["errors"])
        )
    console.print(table)
    result = diagnose(LLM(settings) if model else None, spans)
    for suspect in result.suspects:
        console.print(f"Suspect: {suspect.name} at {suspect.start_ms:.0f} ms ({suspect.why})")
    markdown = postmortem_markdown(result, environment_snapshot(), system_state())
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    target = settings.postmortems_dir / f"rca-{stamp}.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(markdown, encoding="utf-8")
    console.print(f"[bold]Root cause:[/] {result.cause.root_cause_span} ({result.decided_by})")
    console.print(result.cause.explanation)
    console.print(f"Post-mortem: {target}")


@heal_app.command("features")
def heal_features(
    days: Annotated[int, typer.Option(min=7, max=90, help="Days of the daily job to replay")] = 21,
    ttl: Annotated[int, typer.Option(min=7, max=365, help="Days a feature may live")] = 21,
    later: Annotated[int, typer.Option(min=0, max=60, help="Pretend it's N days later")] = 0,
    outage: Annotated[int, typer.Option(min=0, max=5, help="Days the job did not run")] = 3,
    live: Annotated[int, typer.Option(min=3, max=14, help="Recent days compared for drift")] = 7,
) -> None:
    """One round of the data steward: daily job, gaps, schema, time-to-live, drift."""
    settings = get_settings()
    today = datetime.now(UTC).date() + timedelta(days=later)
    carriers = SeedData(settings.data_dir).carriers
    log = DeliveryLog(
        carriers,
        decimals_from=today - timedelta(days=1),
        storm_from=today - timedelta(days=6),
    )
    store = FeatureStore(settings.features_db)
    try:
        skipped = {today - timedelta(days=10 + n) for n in range(outage)}
        changes: list[str] = []
        written = 0
        for n in range(days - 1, -1, -1):
            day = today - timedelta(days=n)
            if day not in skipped:
                changes += store.write_day(day, log.rows(day))
                written += 1
        console.print(f"Daily job: wrote {written} of the last {days} days (it missed {outage}).")
        filled = store.backfill(log, today - timedelta(days=ttl - 1), today)
        if filled:
            listed = ", ".join(day.isoformat() for day in filled)
            console.print(f"Gaps found: {listed} → backfilled from the delivery log")
        else:
            console.print("Gaps found: none")
        for change in changes:
            console.print(f"Schema evolved: {change} (version {store.schema_version()})")
        kind = store.column_type("on_time_pct")
        console.print(f"Schema: on_time_pct is {kind}, version {store.schema_version()}")
        purged = store.purge(today, ttl)
        console.print(f"Time-to-live {ttl} days: purged {purged} old row(s)")
        table = Table(title=f"Feature drift: last {live} days vs the older days in the store")
        for column in ("Carrier", "Baseline on-time %", "Live on-time %", "z", "Drifted"):
            table.add_column(column)
        for row in store.drift(sorted(carriers), today, live, ttl):
            table.add_row(
                row.carrier_id,
                f"{row.baseline_mean:.1f}",
                f"{row.live_mean:.1f}",
                f"{row.z:+.1f}",
                "YES" if row.drifted else "no",
            )
        console.print(table)
    finally:
        store.close()


@heal_app.command("ci")
def heal_ci(
    offline: Annotated[bool, typer.Option(help="Practise on the saved logs")] = False,
    limit: Annotated[int, typer.Option(min=1, max=20, help="Failed runs to read")] = 3,
    apply: Annotated[bool, typer.Option(help="Really re-run infrastructure flaws")] = False,
    model: Annotated[bool, typer.Option(help="Ask the model about unclear logs")] = True,
) -> None:
    """Read failed GitHub Actions jobs, sort code bugs from infrastructure flaws, re-run safely."""
    settings = get_settings()
    gate = RetryGate(settings.ci_dir / "retries.json", settings.max_ci_retries)
    ci = None
    if offline:
        jobs = sample_jobs(settings.ci_logs_dir)
    else:
        token = settings.github_token.get_secret_value()
        if not token or not settings.github_repo:
            console.print("[red]Set SHQ_GITHUB_TOKEN and SHQ_GITHUB_REPO in .env, or --offline.[/]")
            raise typer.Exit(code=1)
        ci = GitHubCI(token, settings.github_repo)
        jobs = ci.failed_jobs(limit)
    if not jobs:
        console.print("No failed runs. All green!")
        return
    llm = LLM(settings) if model else None
    table = Table(title=f"{len(jobs)} failed job(s)")
    for column in ("Job", "Verdict", "By", "Deciding line", "Action"):
        table.add_column(column)
    for job in jobs:
        diagnosis = classify_log(job.log, llm)
        allowed, why = gate.decide(job, diagnosis)
        if allowed and apply:
            if ci is not None:
                ci.rerun(job.run_id)
            gate.record(job, diagnosis)
            action = "re-run started" if ci is not None else "re-run (practice)"
        elif allowed:
            action = "would re-run (add --apply)"
        else:
            action = why
        evidence = diagnosis.evidence
        line = evidence if len(evidence) <= 70 else evidence[:67] + "..."
        table.add_row(job.job_name, diagnosis.verdict, diagnosis.decided_by, line, action)
    console.print(table)


registry_app = typer.Typer(help="Agent releases: deploy, watch, roll back, freeze.")
heal_app.add_typer(registry_app, name="registry")


@registry_app.command("deploy")
def registry_deploy(
    profile: Annotated[str, typer.Option(help="Personnel file name")] = "dispatcher",
    model: Annotated[str | None, typer.Option(help="Chat model (default: SHQ_CHAT_MODEL)")] = None,
    sampling: Annotated[str, typer.Option(help="logic, balanced or creative")] = "logic",
) -> None:
    """Register a new release of an agent configuration and make it the active one."""
    settings = get_settings()
    path = settings.profiles_dir / f"{profile}.yaml"
    if not path.exists() or sampling not in ("logic", "balanced", "creative"):
        console.print("[red]Unknown personnel file or sampling preset.[/]")
        raise typer.Exit(code=1)
    registry = Registry(settings.registry_file)
    try:
        release = registry.deploy(
            profile, path, model or settings.chat_model, sampling, datetime.now(UTC)
        )
    except DeployFrozen as error:
        console.print(f"[red]Deploy refused: {error}[/]")
        raise typer.Exit(code=1) from error
    console.print(
        f"Deployed {release.version}: {release.profile} on {release.model}, "
        f"sampling {release.sampling}, hash {release.config_hash}"
    )


@registry_app.command("watch")
def registry_watch(
    simulate: Annotated[str | None, typer.Option(help="good or bad: practice traffic")] = None,
) -> None:
    """Health sentinel for the active release: keep it, or roll back and freeze."""
    settings = get_settings()
    registry = Registry(settings.registry_file)
    active = registry.active
    if active is None:
        console.print("Nothing deployed yet. Run `sovereign-hq heal registry deploy` first.")
        return
    if simulate in ("good", "bad"):
        spans = simulated_traffic(active.version, simulate == "good")
    else:
        spans = spans_since(settings.spans_dir, active.created_at)
    health = check_health(spans, settings.p99_limit_ms, settings.error_rate_limit)
    console.print(
        f"{active.version}: {health.calls} calls, p99 {health.p99_ms:.0f} ms, "
        f"errors {health.error_rate:.0%}"
    )
    if health.healthy:
        registry.mark_good()
        console.print(f"[green]{active.version} is healthy and marked good.[/]")
        return
    if health.calls < 10:
        console.print(f"Not enough traffic to judge yet ({health.problems[0]}).")
        return
    reason = f"{active.version} unhealthy: {'; '.join(health.problems)}"
    target = registry.rollback(reason, datetime.now(UTC), settings.freeze_hours)
    if target is None:
        console.print(f"[red]{reason}. No earlier good release to return to: call a person![/]")
    else:
        console.print(f"[red]{reason}[/]")
        console.print(f"Rolled back: active release is now {target.version}.")
    console.print(f"Deploys frozen for {settings.freeze_hours:g} hours.")


@registry_app.command("status")
def registry_status() -> None:
    """All releases, the active pointer and any freeze."""
    registry = Registry(get_settings().registry_file)
    table = Table(title="Agent releases")
    for column in ("Version", "Profile", "Model", "Sampling", "Hash", "Status", "Active"):
        table.add_column(column)
    for item in registry.state.releases:
        active = "yes" if item.version == registry.state.active else ""
        table.add_row(
            item.version, item.profile, item.model, item.sampling, item.config_hash,
            item.status, active,
        )  # fmt: skip
    console.print(table)
    freeze = registry.frozen(datetime.now(UTC))
    if freeze:
        console.print(f"Frozen until {freeze.until:%Y-%m-%d %H:%M} UTC: {freeze.reason}")


@registry_app.command("unfreeze")
def registry_unfreeze() -> None:
    """A person has looked: allow deploys again."""
    Registry(get_settings().registry_file).unfreeze()
    console.print("Freeze lifted. Deploys are allowed again.")


def git(*args: str, cwd: Path | None = None) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)
    return done.stdout.strip()


@heal_app.command("pr")
def heal_pr(
    issue: Annotated[Path | None, typer.Option(help="Bug report as a text file")] = None,
    open_pr: Annotated[bool, typer.Option(help="Push the branch and open a draft PR")] = False,
) -> None:
    """Fix a bug report in a separate worktree, check it with ruff and pytest, offer it as a PR."""
    settings = get_settings()
    text = (issue or settings.issue_file).read_text(encoding="utf-8")
    title = text.strip().splitlines()[0]
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:40]
    branch = f"bot/{slug}-{datetime.now(UTC):%Y%m%d%H%M%S}"
    root = Path(git("rev-parse", "--show-toplevel"))
    worktree = Path(tempfile.mkdtemp(prefix="shq-bot-")) / "work"
    git("worktree", "add", "-q", "-b", branch, str(worktree), "HEAD", cwd=root)
    try:
        result = PRBot(LLM(settings), root).fix(text, worktree)
        for number, check in enumerate(result.rounds, start=1):
            colour = "green" if check.ok else "yellow"
            console.print(f"[{colour}]Round {number}:[/] {check.output.splitlines()[-1]}")
        if not result.ok or result.changeset is None:
            console.print("[red]No fix passed the checks. Nothing is pushed.[/]")
            if result.rounds:
                console.print(result.rounds[-1].output, markup=False, highlight=False)
            raise typer.Exit(code=1)
        console.print(f"[bold]{result.changeset.title}[/]")
        git("add", "-A", cwd=worktree)  # new test files count too
        console.print(git("diff", "--cached", "--stat", cwd=worktree), markup=False)
        if not open_pr:
            console.print(f"Checks passed on branch {branch}. Add --open-pr to send it to GitHub.")
            return
        token = settings.github_token.get_secret_value()
        if not token or not settings.github_repo:
            console.print("[red]Set SHQ_GITHUB_TOKEN and SHQ_GITHUB_REPO in .env first.[/]")
            raise typer.Exit(code=1)
        git("commit", "-q", "-m", result.changeset.title, cwd=worktree)
        git("push", "-q", "-u", "origin", branch, cwd=worktree)
        pull = GitHubCI(token, settings.github_repo).repo.create_pull(
            base="main", head=branch, title=result.changeset.title,
            body=result.changeset.body + "\n\n_Opened by the Sovereign HQ PR bot. "
            "ruff and pytest passed in a clean worktree. Please review before merging._",
            draft=True,
        )  # fmt: skip
        console.print(f"Draft pull request: {pull.html_url}")
    finally:
        git("worktree", "remove", "--force", str(worktree), cwd=root)


def hotspot_table(title: str, spots: list) -> Table:
    table = Table(title=title)
    for column in ("Where", "Calls", "Total ms", "Mean ms"):
        table.add_column(column)
    for spot in spots:
        table.add_row(spot.name, str(spot.calls), f"{spot.total_ms:.1f}", f"{spot.mean_ms:.2f}")
    return table


@heal_app.command("evolve")
def heal_evolve(
    calls_per_day: Annotated[int | None, typer.Option(help="How often the function runs")] = None,
) -> None:
    """Find hot paths, let the optimizer agent rewrite one, race it, keep it only if it pays."""
    settings = get_settings()
    spans = spans_since(settings.spans_dir, datetime.fromtimestamp(0, UTC))
    if spans:
        console.print(hotspot_table("Agent hot spots (your traces)", span_hotspots(spans)))
    shipments = list(SeedData(settings.data_dir).shipments.values())
    state = {"quotes": make_quotes(shipments)}
    spots = profile_hotspots(lane_report, state)
    console.print(hotspot_table("Code hot spots (profile of the lane report)", spots))
    llm = LLM(settings)
    rewrite, prompt_tokens, completion_tokens = propose_rewrite(llm, function_source(lane_report))
    token_cost = load_prices(settings.prices_file).cost(llm.model, prompt_tokens, completion_tokens)
    console.print(f"Optimizer: {rewrite.explanation}")
    console.print(f"Tokens: {prompt_tokens} + {completion_tokens}, cost ${token_cost:.6f}")
    original = function_source(lane_report)
    sandbox = DockerSandbox(timeout=120)
    try:
        race = benchmark(sandbox.run, original, rewrite.code, "lane_report", state)
    except RuntimeError as error:
        console.print(f"[red]The rewrite didn't run: {error}. Keeping the original.[/]")
        raise typer.Exit(code=1) from error
    console.print(
        f"Race: original {race.original_ms:.2f} ms, rewrite {race.candidate_ms:.2f} ms "
        f"({race.speedup:.1f}x), same result: {'yes' if race.same else 'NO'}"
    )
    verdict = cost_benefit(
        race,
        token_cost,
        calls_per_day or settings.hot_calls_per_day,
        settings.cpu_dollars_per_hour,
        settings.max_payback_days,
    )
    if verdict.accept:
        console.print(
            f"[green]Keep it:[/] saves ${verdict.daily_saving:.4f} a day, "
            f"pays back its tokens in {verdict.payback_days:.2f} days."
        )
        console.print(rewrite.code, markup=False, highlight=False)
        console.print("Turn it into a reviewed change with `sovereign-hq heal pr` (Lab 79).")
    else:
        console.print(f"[yellow]Keep the original:[/] {'; '.join(verdict.reasons)}")
