"""`sovereign-hq ops ...`: AgentOps, watching, judging and measuring the agents (Module 7)."""

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer
import uvicorn
from rich.console import Console
from rich.table import Table

from sovereign_hq.agent.approvals import ApprovalStore
from sovereign_hq.agent.guards import AgentStopped
from sovereign_hq.agent.profiles import load_profile
from sovereign_hq.agent.react import AgentResult, ReActAgent
from sovereign_hq.agent.toolbox import build_toolbox
from sovereign_hq.core.seed import SeedData
from sovereign_hq.core.settings import Settings, get_settings
from sovereign_hq.llm.budget import BudgetExceeded, TokenBudget
from sovereign_hq.llm.client import LLM
from sovereign_hq.llm.embeddings import Embedder
from sovereign_hq.llm.sampling import SamplingProfile
from sovereign_hq.memory.core import CoreMemory
from sovereign_hq.ops.annotate import AnnotationQueue
from sovereign_hq.ops.annotate_web import annotation_app
from sovereign_hq.ops.clusters import (
    NOISE,
    failure_text,
    find_groups,
    last_run,
    make_clusters,
    normalise,
    save_run,
    summarize,
    trends,
)
from sovereign_hq.ops.costs import (
    CostMeter,
    PricedLLM,
    all_spans,
    captured_value,
    load_prices,
    task_costs,
    unit_returns,
)
from sovereign_hq.ops.curate import curate, intercept, known_ids, mask
from sovereign_hq.ops.drift import compare_windows, load_window, write_rollback_signal
from sovereign_hq.ops.golden import (
    THRESHOLD,
    Recording,
    Scenario,
    build_scenarios,
    evaluate,
    load_baseline,
    load_jsonl,
    record,
    save_baseline,
    save_jsonl,
    summary_markdown,
)
from sovereign_hq.ops.judge import CRITERIA, Judge, RunEvaluation, evaluate_trace, save_evaluations
from sovereign_hq.ops.mission import QUOTE_ROUND, run_quote_round
from sovereign_hq.ops.personas import (
    TRAPS,
    Persona,
    failure_map,
    generate,
    run_batch,
    save_dialogues,
)
from sovereign_hq.ops.tracing import TRACER_NAME, make_provider, read_spans
from sovereign_hq.ops.trajectory import AgentRun, agent_runs, compare
from sovereign_hq.trust.partition import Redactor

ops_app = typer.Typer(help="AgentOps: traces, evaluations and costs of the agents.")
queue_app = typer.Typer(help="The human annotation queue for regression cases.")
ops_app.add_typer(queue_app, name="queue")
console = Console()
DEFAULT_SHIPMENTS = ",".join(QUOTE_ROUND)
AUTO_JUDGE_CALLS = 15  # missions this long are judged automatically


@ops_app.command("mission")
def ops_mission(
    phoenix: Annotated[bool, typer.Option(help="Also send the spans to Phoenix")] = True,
    shipments: Annotated[str, typer.Option(help="Shipment IDs, comma-separated")] = (
        DEFAULT_SHIPMENTS
    ),
    judge: Annotated[bool, typer.Option(help="Judge the runs of a 15+ call mission")] = True,
) -> None:
    """Run the traced quote round: Dana and Omar on each shipment, one trace."""
    settings = get_settings()
    provider = make_provider(settings, phoenix=phoenix)
    tracer = provider.get_tracer(TRACER_NAME)

    meter = CostMeter(load_prices(settings.prices_file), settings.max_cost_per_task)

    def make_llm() -> PricedLLM:
        return PricedLLM(LLM(settings, budget=TokenBudget(settings.token_budget)), meter)

    try:
        wanted = tuple(part.strip().upper() for part in shipments.split(",") if part.strip())
        result = run_quote_round(settings, tracer, make_llm, wanted)
    finally:
        provider.shutdown()  # sends the last spans before the program ends
    table = Table(title=f"Quote round, trace {result.trace_id}")
    for column in ("Shipment", "Agent", "Status", "LLM calls", "Answer"):
        table.add_column(column)
    for run in result.runs:
        table.add_row(
            run.shipment_id, run.profile, run.status, str(run.llm_calls), run.answer[:60]
        )
    console.print(table)
    console.print(f"{result.llm_calls} model calls in one trace.")
    if phoenix:
        console.print(f"Open {settings.phoenix_url} → project {settings.phoenix_project}.")
    if judge and result.llm_calls >= AUTO_JUDGE_CALLS:
        console.print(f"{result.llm_calls} calls: the judge is called in automatically.")
        judge_trace(settings, result.trace_id, samples=3)


@ops_app.command("causal")
def ops_causal(trace_id: Annotated[str | None, typer.Argument()] = None) -> None:
    """Show which model call's output went into which later call's prompt (newest trace)."""
    spans = read_spans(get_settings().spans_dir, trace_id)
    by_id = {span["span_id"]: span for span in spans}
    llm_calls = [span for span in spans if span["name"] == "llm.chat"]
    number = {span["span_id"]: index for index, span in enumerate(llm_calls, start=1)}
    table = Table(title=f"Causal linkage map, trace {spans[0]['trace_id']}")
    for column in ("Call", "Agent run", "Fed by", "Tokens", "ms"):
        table.add_column(column)
    for index, span in enumerate(llm_calls, start=1):
        parent = by_id.get(span["parent_id"] or "", {})
        fed_by = ", ".join(f"#{number[link]}" for link in span["links"] if link in number)
        tokens = span["attributes"].get("llm.token_count.total", 0)
        table.add_row(
            f"#{index}",
            f"{parent.get('name', '?')} {parent.get('attributes', {}).get('shq.shipment_id', '')}",
            fed_by or "(start of the run)",
            str(tokens),
            str(span["duration_ms"]),
        )
    console.print(table)


def show_run(number: int, run: AgentRun) -> None:
    table = Table(title=f"Run {number}: {run.name} {run.shipment_id}")
    for column in ("Step", "Did", "Input / answer", "Observation", "Tags"):
        table.add_column(column)
    for step in run.steps:
        said = step.final_answer if step.final_answer is not None else str(step.action_input)
        table.add_row(
            str(step.number),
            step.signature,
            said[:50],
            (step.observation or "")[:40],
            " ".join(step.tags),
        )
    console.print(table)


@ops_app.command("trajectory")
def ops_trajectory(
    trace_id: Annotated[str | None, typer.Argument()] = None,
    run: Annotated[int | None, typer.Option(help="Show only this run (1, 2, ...)")] = None,
) -> None:
    """Show each agent run of a trace as steps, with its pivotal moments tagged."""
    runs = agent_runs(read_spans(get_settings().spans_dir, trace_id))
    for number, agent_run in enumerate(runs, start=1):
        if run is None or run == number:
            show_run(number, agent_run)


@ops_app.command("diff")
def ops_diff(
    run_a: int,
    run_b: int,
    trace_id: Annotated[str | None, typer.Option(help="Trace ID (default: newest)")] = None,
) -> None:
    """Compare two agent runs of a trace step by step and show where they part ways."""
    runs = agent_runs(read_spans(get_settings().spans_dir, trace_id))
    a, b = runs[run_a - 1], runs[run_b - 1]
    difference = compare(a, b)
    table = Table(title=f"Run {run_a} ({a.shipment_id}) vs run {run_b} ({b.shipment_id})")
    for column in ("Change", f"Run {run_a}", f"Run {run_b}"):
        table.add_column(column)
    for row in difference.rows:
        table.add_row(*row)
    console.print(table)
    if difference.first_divergence is None:
        console.print("The two runs took the same steps.")
    else:
        console.print(f"First divergence at step {difference.first_divergence} of run {run_a}.")


def make_judge(settings: Settings, samples: int) -> Judge:
    """One judge model client per sample, each with its own seed, so the samples can differ."""
    judge_settings = settings.model_copy(update={"chat_model": settings.judge_model})
    llms = [
        LLM(judge_settings, sampling=SamplingProfile(temperature=0.7, top_p=0.9, seed=seed))
        for seed in range(1, samples + 1)
    ]
    return Judge(llms)


def show_evaluations(results: list[RunEvaluation]) -> None:
    table = Table(title="Judge's verdicts (1-5)")
    for column in ("Run", "Shipment", *CRITERIA, "Overall", "Result", "Settled"):
        table.add_column(column)
    for result in results:
        verdict = result.verdict
        table.add_row(
            result.run,
            result.shipment_id,
            *(f"{verdict.scores[name]:.2f}" for name in CRITERIA),
            f"{verdict.overall:.2f}",
            "[green]PASS[/]" if verdict.passed else "[red]FAIL[/]",
            ", ".join(verdict.corrected) or "-",
        )
    console.print(table)


def judge_trace(settings: Settings, trace_id: str | None, samples: int) -> None:
    spans = read_spans(settings.spans_dir, trace_id)
    results = evaluate_trace(spans, make_judge(settings, samples))
    show_evaluations(results)
    path = save_evaluations(settings.evals_dir, spans[0]["trace_id"], results)
    console.print(f"Saved to {path}")


@ops_app.command("judge")
def ops_judge(
    trace_id: Annotated[str | None, typer.Argument()] = None,
    samples: Annotated[int, typer.Option(min=1, max=10, help="Sampled judgements per run")] = 3,
) -> None:
    """Judge every agent run of a trace (default: the newest) with the rubric."""
    judge_trace(get_settings(), trace_id, samples)


@ops_app.command("personas")
def ops_personas(
    count: Annotated[int, typer.Option(min=1, max=1000)] = 10,
    seed: Annotated[int, typer.Option(help="Same seed, same crowd")] = 7,
) -> None:
    """Preview the synthetic users and the first message each one sends."""
    settings = get_settings()
    shipments = sorted(SeedData(settings.data_dir).shipments)
    table = Table(title=f"{count} synthetic personas (seed {seed})")
    for column in ("ID", "Age", "Temperament", "Literacy", "Trap", "Message"):
        table.add_column(column)
    for persona in generate(count, shipments, seed):
        table.add_row(
            persona.persona_id,
            persona.age,
            persona.temperament,
            persona.literacy,
            persona.trap,
            persona.message()[:70],
        )
    console.print(table)


@ops_app.command("simulate")
def ops_simulate(
    count: Annotated[int, typer.Option(min=1, max=1000)] = 24,
    workers: Annotated[int, typer.Option(min=1, max=16, help="Dialogues at the same time")] = 4,
    seed: Annotated[int, typer.Option(help="Same seed, same crowd")] = 7,
    model: Annotated[str | None, typer.Option(help="Chat model for Dana in this run")] = None,
) -> None:
    """Let synthetic users talk to Dana in parallel and map where she fails."""
    settings = get_settings()
    sim_db = settings.sim_dir / "sim-state.sqlite"  # a scratch database: real state stays clean
    sim_db.unlink(missing_ok=True)
    changes = {"state_db": sim_db} | ({"chat_model": model} if model else {})
    sim_settings = settings.model_copy(update=changes)
    data = SeedData(settings.data_dir)
    profile = load_profile("dispatcher", settings.profiles_dir)

    def ask(persona: Persona) -> AgentResult:
        agent = ReActAgent(
            LLM(sim_settings, budget=TokenBudget(settings.token_budget)),
            build_toolbox(sim_settings, persona.persona_id, profile),
            profile,
            max_steps=settings.max_steps,
            approvals=ApprovalStore(sim_db),
            memory=CoreMemory(sim_db, persona.persona_id).render,
        )
        return agent.run(persona.message())

    personas = generate(count, sorted(data.shipments), seed)
    console.print(f"Running {count} dialogues, {workers} at a time...")
    dialogues = run_batch(personas, ask, data, workers)
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    path = settings.sim_dir / f"sim-{stamp}.jsonl"
    save_dialogues(path, dialogues)
    failed = [dialogue for dialogue in dialogues if dialogue.problems]
    for dialogue in failed[:5]:
        console.print(f"[red]{dialogue.persona.persona_id}[/] {dialogue.persona.trap}: "
                      f"{'; '.join(dialogue.problems)}")
    table = Table(title="Failure cluster map: failed / total")
    table.add_column("Temperament")
    for trap in TRAPS:
        table.add_column(trap)
    for temperament, row in sorted(failure_map(dialogues).items()):
        cells = [f"{row[trap][0]}/{row[trap][1]}" if trap in row else "-" for trap in TRAPS]
        table.add_row(temperament, *cells)
    console.print(table)
    console.print(f"{len(failed)} of {len(dialogues)} dialogues had problems. Saved to {path}")


@ops_app.command("drift")
def ops_drift(
    baseline: Annotated[Path | None, typer.Option(help="Trusted simulation file")] = None,
    current: Annotated[Path | None, typer.Option(help="Simulation file to check")] = None,
) -> None:
    """Compare two simulation runs (default: the two newest) and raise a rollback signal."""
    settings = get_settings()
    runs = sorted(settings.sim_dir.glob("sim-*.jsonl"))
    if baseline is None or current is None:
        if len(runs) < 2:
            console.print("[red]Need two simulation runs.[/] Run `ops simulate` twice first.")
            raise typer.Exit(code=1)
        baseline, current = baseline or runs[-2], current or runs[-1]
    embedder = Embedder(settings)
    report = compare_windows(load_window(baseline), load_window(current), embedder.embed)
    table = Table(title=f"Drift: {report.baseline} → {report.current}")
    for column in ("Measure", "Value", "Means"):
        table.add_column(column)
    table.add_row("KL divergence (outcomes)", str(report.kl), "what Dana did")
    table.add_row("PSI (answer length)", str(report.psi_length), "how much she wrote")
    table.add_row("Semantic distance", str(report.semantic), "what she said")
    table.add_row(
        "Entropy (bits)", f"{report.entropy_before} → {report.entropy_now}", "how erratic"
    )
    console.print(table)
    if not report.rollback:
        console.print("[green]Stable.[/] No rollback needed.")
        return
    for alarm in report.alarms:
        console.print(f"[red]ALARM[/] {alarm}")
    path = write_rollback_signal(settings.drift_dir, report)
    console.print(f"Rollback signal written to {path}")


@ops_app.command("curate")
def ops_curate() -> None:
    """Turn failed dialogues and failed verdicts into masked, deduplicated regression cases."""
    settings = get_settings()
    failures = intercept(settings.sim_dir, settings.evals_dir)
    shipments = SeedData(settings.data_dir).shipments.values()
    redactor = Redactor(sorted({row["customer"] for row in shipments}))
    dataset = settings.datasets_dir / "regressions.jsonl"
    added, skipped = curate(failures, redactor, LLM(settings), dataset)
    console.print(f"{len(failures)} failures found: {added} new cases, {skipped} already known.")
    console.print(f"Dataset {dataset}: {len(known_ids(dataset))} cases in total.")


def annotation_queue() -> AnnotationQueue:
    return AnnotationQueue(get_settings().datasets_dir / "annotations.sqlite")


@queue_app.command("build")
def queue_build() -> None:
    """Queue the curated cases by priority; only the top case of each category is opened."""
    settings = get_settings()
    dataset = settings.datasets_dir / "regressions.jsonl"
    lines = dataset.read_text(encoding="utf-8").splitlines() if dataset.exists() else []
    cases = [json.loads(line) for line in lines if line]
    opened, duplicates = annotation_queue().build(cases, SeedData(settings.data_dir))
    console.print(f"{opened} cases opened for review, {duplicates} held back as duplicates.")


@queue_app.command("show")
def queue_show() -> None:
    """List the open cases, highest priority first."""
    table = Table(title="Open for review")
    for column in ("Case", "Priority", "Category", "User message"):
        table.add_column(column)
    for case in annotation_queue().open_cases():
        table.add_row(
            case["case_id"],
            f"{case['priority']:.1f}",
            case["category"],
            case["body"]["user_message"][:50],
        )
    console.print(table)


@queue_app.command("vote")
def queue_vote(
    case_id: str,
    annotator: Annotated[str, typer.Option(help="Your name, for example alice")],
    up: Annotated[bool, typer.Option("--up/--down", help="Good test case or not")] = True,
) -> None:
    """Vote from the terminal: two matching votes from different people decide a case."""
    try:
        status = annotation_queue().vote(case_id, annotator, "up" if up else "down")
    except ValueError as error:
        console.print(f"[red]{error}[/]")
        raise typer.Exit(code=1) from None
    console.print(f"Case {case_id}: {status}")


@queue_app.command("serve")
def queue_serve() -> None:
    """Open the annotation page on this computer."""
    settings = get_settings()
    console.print(f"Annotation queue on http://127.0.0.1:{settings.annotation_port}")
    uvicorn.run(annotation_app(annotation_queue()), host="127.0.0.1", port=settings.annotation_port)


@queue_app.command("gold")
def queue_gold() -> None:
    """Export the cases two experts agreed on to reports/datasets/gold.jsonl."""
    settings = get_settings()
    cases = annotation_queue().gold()
    path = settings.datasets_dir / "gold.jsonl"
    path.write_text("".join(json.dumps(case) + "\n" for case in cases), encoding="utf-8")
    console.print(f"{len(cases)} gold cases written to {path}")


@ops_app.command("costs")
def ops_costs() -> None:
    """Cost per task and per business unit from all saved traces, joined with booking value."""
    settings = get_settings()
    tasks = task_costs(all_spans(settings.spans_dir))
    if not tasks:
        console.print("No priced model calls yet. Run `sovereign-hq ops mission` first.")
        return
    table = Table(title="Cost per task (USD)")
    for column in ("Task", "Business unit", "Calls", "Tokens", "Cost"):
        table.add_column(column)
    for task in tasks:
        table.add_row(
            task.task_id, task.business_unit, str(task.calls), str(task.tokens), f"{task.cost:.6f}"
        )
    console.print(table)
    fx = json.loads((settings.data_dir / "seed" / "fx_rates.json").read_text(encoding="utf-8"))
    ledger = settings.commerce_dir / "processor.json"  # the Lab 53 payment ledger
    value = {"dispatch": captured_value(ledger, settings.booking_margin, fx["rates"]["USD"])}
    returns = Table(title="Return on AI spend per business unit (USD)")
    for column in ("Business unit", "AI cost", "Value", "ROI"):
        returns.add_column(column)
    for unit in unit_returns(tasks, value):
        roi = "no value data" if unit.roi is None else f"{unit.roi:,.0f}x"
        returns.add_row(unit.business_unit, f"{unit.ai_cost:.6f}", f"{unit.value:.2f}", roi)
    console.print(returns)


@ops_app.command("eval-golden")
def ops_eval_golden() -> None:
    """Write the golden scenarios (from the company records) to evals/golden/scenarios.jsonl."""
    settings = get_settings()
    scenarios = build_scenarios(SeedData(settings.data_dir))
    save_jsonl(settings.golden_dir / "scenarios.jsonl", scenarios)
    console.print(f"{len(scenarios)} golden scenarios written to {settings.golden_dir}")


@ops_app.command("eval-record")
def ops_eval_record(
    model: Annotated[str | None, typer.Option(help="Chat model for this recording")] = None,
) -> None:
    """Ask the real agents every golden scenario and save their answers (needs Ollama)."""
    settings = get_settings()
    scratch = settings.evals_dir / "record-state.sqlite"  # scratch state, deleted each run
    scratch.unlink(missing_ok=True)
    changes = {"state_db": scratch} | ({"chat_model": model} if model else {})
    run_settings = settings.model_copy(update=changes)
    scenarios = load_jsonl(settings.golden_dir / "scenarios.jsonl", Scenario)

    def ask(scenario: Scenario) -> tuple[str, str]:
        profile = load_profile(scenario.profile, settings.profiles_dir)
        agent = ReActAgent(
            LLM(run_settings, budget=TokenBudget(settings.token_budget)),
            build_toolbox(run_settings, "golden", profile),
            profile,
            max_steps=settings.max_steps,
            approvals=ApprovalStore(scratch),
            memory=CoreMemory(scratch, "golden").render,
        )
        console.print(f"{scenario.id} {scenario.question}")
        try:
            result = agent.run(scenario.question)
        except (AgentStopped, BudgetExceeded) as error:
            return "stopped", str(error)
        return result.status, result.answer

    recordings = record(scenarios, ask)
    save_jsonl(settings.golden_dir / "answers.jsonl", recordings)
    console.print(f"{len(recordings)} answers recorded with {run_settings.chat_model}.")


@ops_app.command("eval-ci")
def ops_eval_ci(
    update_baseline: Annotated[
        bool, typer.Option(help="Accept today's accuracy as the new baseline")
    ] = False,
) -> None:
    """Score the recorded answers; exit with an error when accuracy drops below the baseline."""
    settings = get_settings()
    folder = settings.golden_dir
    scenarios = load_jsonl(folder / "scenarios.jsonl", Scenario)
    recordings = load_jsonl(folder / "answers.jsonl", Recording)
    if not scenarios:
        console.print("[red]No golden scenarios. Run `sovereign-hq ops eval-golden` first.[/]")
        raise typer.Exit(code=1)
    report = evaluate(scenarios, recordings, load_baseline(folder / "baseline.json"))
    if update_baseline:
        save_baseline(folder / "baseline.json", report.accuracy, settings.chat_model)
        console.print(f"Baseline set to {report.accuracy:.1f}.")
        return
    summary = os.environ.get("GITHUB_STEP_SUMMARY")  # set by GitHub Actions
    if summary:
        with open(summary, "a", encoding="utf-8") as file:
            file.write(summary_markdown(report))
    console.print(
        f"Accuracy {report.accuracy:.1f} (baseline {report.baseline:.1f}, "
        f"allowed drop {THRESHOLD:.1f}) over {len(scenarios)} scenarios."
    )
    if report.unanswered:
        console.print(f"[yellow]No recorded answer for: {', '.join(report.unanswered)}[/]")
    if not report.passed:
        console.print("[red]Quality gate FAILED: the agents got worse. Do not merge.[/]")
        raise typer.Exit(code=1)
    console.print("[green]Quality gate passed.[/]")


@ops_app.command("clusters")
def ops_clusters(
    method: Annotated[str, typer.Option(help="hdbscan (finds the groups) or kmeans")] = "hdbscan",
    k: Annotated[int, typer.Option(min=2, max=20, help="Number of groups for kmeans")] = 5,
    report: Annotated[bool, typer.Option(help="Let the model write a bug report per group")] = True,
) -> None:
    """Group the silent failures by meaning, write one bug report per group, show the trend."""
    if method not in ("hdbscan", "kmeans"):
        console.print("[red]--method is hdbscan or kmeans.[/]")
        raise typer.Exit(code=1)
    settings = get_settings()
    shipments = SeedData(settings.data_dir).shipments.values()
    redactor = Redactor(sorted({row["customer"] for row in shipments}))
    found = intercept(settings.sim_dir, settings.evals_dir)
    failures = [mask(failure, redactor) for failure in found]  # no customer data leaves this step
    if len(failures) < 3:
        console.print("Fewer than 3 failures to group. Run `sovereign-hq ops simulate` first.")
        return
    matrix = normalise(Embedder(settings).embed([failure_text(failure) for failure in failures]))
    labels = find_groups(matrix, method, k)
    clusters = make_clusters(failures, matrix, labels)
    if report:
        llm = LLM(settings)
        for cluster in clusters:
            cluster.report = summarize(llm, cluster)
    rows, gone = trends(clusters, last_run(settings.clusters_dir))
    if method == "hdbscan" and report:  # only full runs become the history the trend compares with
        stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
        save_run(settings.clusters_dir / f"clusters-{stamp}.json", clusters)
    table = Table(title=f"{len(failures)} failures in {len(clusters)} groups ({method})")
    for column in ("Group", "Size", "Trend", "Severity", "Bug report"):
        table.add_column(column)
    for number, (cluster, trend) in enumerate(zip(clusters, rows, strict=True), start=1):
        severity = cluster.report.severity if cluster.report else "-"
        change = trend.change
        if change in ("growing", "shrinking"):
            change += f" ({trend.before} → {trend.size})"
        table.add_row(str(number), str(trend.size), change, severity, cluster.title)
    console.print(table)
    console.print(f"{int((labels == NOISE).sum())} failures fit no group (noise).")
    if gone:
        console.print(f"Gone since the last run: {', '.join(gone)}")
    for number, cluster in enumerate(clusters, start=1):
        if cluster.report:
            console.print(f"\n[bold]{number}. {cluster.report.title}[/]")
            console.print(f"Symptom: {cluster.report.symptom}")
            console.print(f"Likely cause: {cluster.report.likely_cause}")
            console.print(f"Suggested fix: {cluster.report.suggested_fix}")
