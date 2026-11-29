"""The sovereign-hq command line."""

import asyncio
import json
import platform
import random
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Any

import redis
import typer
import uvicorn
from mcp import MCPError
from ollama import Client
from pydantic import ValidationError
from redis.exceptions import ConnectionError as RedisConnectionError
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from sovereign_hq import __version__
from sovereign_hq.agent.approvals import ApprovalStore
from sovereign_hq.agent.briefing import write_brief
from sovereign_hq.agent.guards import AgentStopped
from sovereign_hq.agent.mission import dispatch_mission
from sovereign_hq.agent.profiles import list_profiles, load_profile
from sovereign_hq.agent.react import AgentResult, ReActAgent
from sovereign_hq.agent.toolbox import build_toolbox, make_retriever
from sovereign_hq.agent.tools import build_tools
from sovereign_hq.commerce.cli import commerce_app
from sovereign_hq.core.db import open_db
from sovereign_hq.core.retry import RetryDepthExceeded
from sovereign_hq.core.seed import SeedData
from sovereign_hq.core.settings import Settings, get_settings
from sovereign_hq.core.trace import TraceRecorder, read_trace
from sovereign_hq.federation.cli import fed_app
from sovereign_hq.healing.cli import heal_app
from sovereign_hq.hq.cli import mission_app
from sovereign_hq.llm.budget import BudgetExceeded, TokenBudget
from sovereign_hq.llm.client import LLM
from sovereign_hq.llm.embeddings import Embedder
from sovereign_hq.llm.sampling import PRESETS
from sovereign_hq.llm.structured import StructuredOutputError
from sovereign_hq.mcp_servers import SERVERS, load_server
from sovereign_hq.mcp_servers.aggregator import Aggregator
from sovereign_hq.mcp_servers.host import (
    approve_in_terminal,
    ask_in_terminal,
    connect_remote,
    get_prompt_messages,
    handshake,
    make_sampling_callback,
    parse_pairs,
    stdio_params,
)
from sovereign_hq.mcp_servers.http import MCP_PATH, serve_http
from sovereign_hq.memory.archive import ArchiveMemory, move_to_archive
from sovereign_hq.memory.blackboard import Blackboard, Note
from sovereign_hq.memory.chunking import load_chunks
from sovereign_hq.memory.compress import make_compressor
from sovereign_hq.memory.core import CoreMemory
from sovereign_hq.memory.graph import KnowledgeGraph, build_graph
from sovereign_hq.memory.recall import RecallMemory
from sovereign_hq.memory.sessions import SessionStore, ThreadAccessError
from sovereign_hq.memory.summaries import (
    StoredSummary,
    SummaryStore,
    audit_and_reanchor,
    summarize_thread,
)
from sovereign_hq.memory.vectors import ingest, make_store
from sovereign_hq.ops.cli import ops_app
from sovereign_hq.orchestration.ensemble import Ensemble, Voter
from sovereign_hq.orchestration.interleaved import InterleavedPlanner
from sovereign_hq.orchestration.locks import LockManager, book_slots
from sovereign_hq.orchestration.network import Network, Peer, make_tracker
from sovereign_hq.orchestration.parallel import (
    Branch,
    ParallelSession,
    SharedBoard,
    make_branch_worker,
)
from sovereign_hq.orchestration.prefix import measure_swarm
from sovereign_hq.orchestration.reflection import ReflectionLoop
from sovereign_hq.orchestration.router import Router
from sovereign_hq.orchestration.supervisor import Supervisor, Worker
from sovereign_hq.orchestration.triad import Triad
from sovereign_hq.sovereign.cli import sov_app
from sovereign_hq.trust.cli import trust_app

app = typer.Typer(help="Sovereign HQ: Caravan Logistics' digital headquarters of AI agents.")
approvals_app = typer.Typer(help="Decide on actions that wait for a human.")
app.add_typer(approvals_app, name="approvals")
memory_app = typer.Typer(help="Look into the agents' memory.")
app.add_typer(memory_app, name="memory")
board_app = typer.Typer(help="The team blackboard shared by all agents.")
app.add_typer(board_app, name="board")
mcp_app = typer.Typer(help="Plug the headquarters into MCP hosts.")
app.add_typer(mcp_app, name="mcp")
team_app = typer.Typer(help="Agents working together as a team.")
app.add_typer(team_app, name="team")
app.add_typer(trust_app, name="trust")
app.add_typer(commerce_app, name="commerce")
app.add_typer(ops_app, name="ops")
app.add_typer(heal_app, name="heal")
app.add_typer(fed_app, name="fed")
app.add_typer(sov_app, name="sov")
app.add_typer(mission_app, name="hq")
console = Console()
error_console = Console(stderr=True)


@app.callback()
def main() -> None:
    """Sovereign HQ command line."""


@app.command()
def check() -> None:
    """Check the settings, the Ollama server and the two models."""
    try:
        settings = get_settings()
    except ValidationError as error:
        console.print("[bold red]Settings are not valid. Sovereign HQ will not start.[/]")
        for problem in error.errors():
            name = ".".join(str(part) for part in problem["loc"])
            console.print(f"  [red]✗[/] {name}: {problem['msg']}")
        raise typer.Exit(code=1) from None

    table = Table(title=f"Sovereign HQ {__version__} pre-flight check")
    table.add_column("Item")
    table.add_column("Value")
    table.add_column("Status")
    table.add_row("Python", platform.python_version(), "[green]OK[/]")
    table.add_row("Settings", "loaded", "[green]OK[/]")

    host = str(settings.ollama_host).rstrip("/")
    try:
        models = Client(host=host, timeout=settings.request_timeout).list().models
    except ConnectionError:
        table.add_row("Ollama", host, "[red]NOT REACHABLE[/]")
        console.print(table)
        raise typer.Exit(code=1) from None
    table.add_row("Ollama", host, "[green]OK[/]")

    installed = {m.model for m in models}
    missing = False
    for wanted in (settings.chat_model, settings.embed_model):
        ok = wanted in installed
        missing = missing or not ok
        table.add_row("Model", wanted, "[green]OK[/]" if ok else "[red]NOT PULLED[/]")
    console.print(table)
    if missing:
        raise typer.Exit(code=1)
    console.print("[bold green]All systems go.[/]")


def show_event(kind: str, text: str) -> None:
    """Print each step of the agent's reasoning while it works."""
    colours = {"model": "yellow", "repair": "red", "approval": "magenta"}
    console.print(Panel(text, title=kind, border_style=colours.get(kind, "cyan")))


def make_agent(
    settings: Settings, profile: str, budget: int | None = None, user: str = "ops"
) -> tuple[ReActAgent, TraceRecorder]:
    """Build an agent for one user: tools, memory, guards, budget, approvals and a recorder."""
    agent_profile = load_profile(profile, settings.profiles_dir)
    token_budget = TokenBudget(budget or settings.token_budget, settings.price_per_1k_tokens)
    recorder = TraceRecorder(settings.traces_dir)

    def on_event(kind: str, text: str) -> None:
        show_event(kind, text)
        recorder(kind, text)

    agent = ReActAgent(
        LLM(settings, budget=token_budget),
        build_toolbox(settings, user, agent_profile),
        agent_profile,
        max_steps=settings.max_steps,
        on_event=on_event,
        approvals=ApprovalStore(settings.state_db),
        memory=CoreMemory(settings.state_db, user).render,
        compress=make_compressor(settings.compress_over, settings.compress_ratio),
    )
    return agent, recorder


def show_usage(budget: TokenBudget | None) -> None:
    """Print the token usage and estimated cost of the run."""
    if budget is None:
        return
    table = Table(title="Token usage")
    for column in ("Calls", "Prompt", "Completion", "Total", "Budget", "Cost (EUR)"):
        table.add_column(column, justify="right")
    table.add_row(
        str(budget.calls),
        str(budget.prompt_tokens),
        str(budget.completion_tokens),
        str(budget.used),
        str(budget.max_tokens),
        f"{budget.cost:.4f}",
    )
    console.print(table)


def finish(
    agent: ReActAgent, recorder: TraceRecorder, run: Callable[[], AgentResult]
) -> AgentResult:
    """Run the agent, print its final answer, stop or approval request, and return the result."""
    try:
        result = run()
    except (AgentStopped, RetryDepthExceeded, BudgetExceeded) as error:
        recorder("stopped", str(error))
        console.print(Panel(str(error), title="Agent stopped", border_style="red"))
        show_usage(agent.llm.budget)
        raise typer.Exit(code=1) from None
    recorder(result.status, result.answer)
    show_usage(agent.llm.budget)
    console.print(f"Trace: {recorder.run_id} (sovereign-hq trace {recorder.run_id})")
    if result.status == "awaiting_approval":
        lines = [
            result.answer,
            f"Decide with: sovereign-hq approvals approve {result.approval_id}",
            f"         or: sovereign-hq approvals reject {result.approval_id}",
        ]
        console.print(Panel("\n".join(lines), title="Paused for approval", border_style="magenta"))
        return result
    console.print(
        Panel(result.answer, title=f"Final answer after {result.steps} step(s)", style="bold")
    )
    return result


@app.command()
def ask(
    question: str,
    profile: Annotated[str, typer.Option("--profile", "-p", help="Personnel file name")] = (
        "dispatcher"
    ),
    budget: Annotated[
        int | None, typer.Option("--budget", "-b", min=100, help="Token budget for this run")
    ] = None,
) -> None:
    """Ask one of the agents a question about Caravan Logistics' shipments."""
    agent, recorder = make_agent(get_settings(), profile, budget)
    console.print(f"[bold]{agent.profile.role}[/] ({agent.profile.name}) is working on it...")
    finish(agent, recorder, lambda: agent.run(question))


@app.command()
def dispatch(shipment_id: str) -> None:
    """Run the full dispatch mission for one shipment: check, choose, book, report."""
    settings = get_settings()
    shipment_id = shipment_id.strip().upper()
    if shipment_id not in SeedData(settings.data_dir).shipments:
        console.print(f"[red]No shipment with ID {shipment_id}.[/]")
        raise typer.Exit(code=1)
    agent, recorder = make_agent(settings, "dispatcher")
    console.print(f"[bold]Dispatch mission[/] for {shipment_id}, run {recorder.run_id}")
    finish(agent, recorder, lambda: agent.run(dispatch_mission(shipment_id)))


@app.command()
def chat(
    question: str,
    user: Annotated[str, typer.Option("--user", "-u", help="Who is asking, such as anna")],
    thread: Annotated[
        str | None, typer.Option("--thread", "-t", help="Continue this thread")
    ] = None,
    profile: Annotated[str, typer.Option("--profile", "-p", help="Agent for a new thread")] = (
        "dispatcher"
    ),
) -> None:
    """Talk to an agent in a conversation thread that remembers earlier messages."""
    settings = get_settings()
    sessions = SessionStore(settings.state_db)
    try:
        current = sessions.open_thread(user, thread, profile)
    except (ThreadAccessError, ValueError) as error:
        console.print(f"[red]{error}[/]")
        raise typer.Exit(code=1) from None
    history = sessions.history(current.thread_id, settings.history_tokens)
    console.print(
        f"Thread [bold]{current.thread_id}[/] of {user}: "
        f"{len(history.messages)} earlier message(s) loaded, {history.dropped} left out."
    )
    earlier = history.messages
    summary = SummaryStore(settings.state_db).latest(current.thread_id)
    if history.dropped and summary is not None:
        note = (
            f"Summary of the earlier conversation (messages 1 to {summary.upto_seq}): "
            f"{summary.content.summary}"
        )
        earlier = [{"role": "system", "content": note}, *earlier]
    agent, recorder = make_agent(settings, current.profile, user=user)
    result = finish(agent, recorder, lambda: agent.run(question, history=earlier))
    if result.status == "done":
        recall = RecallMemory(settings.redis_url, settings.recall_ttl_days)
        for role, content in (("user", question), ("assistant", result.answer)):
            seq = sessions.append(current.thread_id, role, content)
            try:
                recall.save(user, current.thread_id, seq, role, content, time.time())
            except RedisConnectionError:
                console.print("[yellow]Redis is not reachable; saved in the thread only.[/]")
    console.print(f'Continue with: sovereign-hq chat "..." -u {user} -t {current.thread_id}')


@app.command()
def threads(user: Annotated[str, typer.Option("--user", "-u", help="User ID")]) -> None:
    """List the conversation threads of one user."""
    table = Table(title=f"Threads of {user}")
    for column in ("Thread", "Agent", "Started (UTC)", "Messages"):
        table.add_column(column)
    for item, count in SessionStore(get_settings().state_db).threads(user):
        table.add_row(item.thread_id, item.profile, item.created_at, str(count))
    console.print(table)


@memory_app.command("show")
def memory_show(user: Annotated[str, typer.Option("--user", "-u", help="User ID")]) -> None:
    """Show the core memory the agents keep about one user."""
    console.print(Panel(CoreMemory(get_settings().state_db, user).render(), title="Core memory"))


@memory_app.command("sync")
def memory_sync(user: Annotated[str, typer.Option("--user", "-u", help="User ID")]) -> None:
    """Copy all saved threads of one user into recall memory (Redis)."""
    settings = get_settings()
    sessions = SessionStore(settings.state_db)
    recall = RecallMemory(settings.redis_url, settings.recall_ttl_days)
    count = 0
    for thread, _ in sessions.threads(user):
        for record in sessions.records(thread.thread_id):
            ts = datetime.fromisoformat(record["created_at"]).timestamp()
            recall.save(
                user, thread.thread_id, record["seq"], record["role"], record["content"], ts
            )
            count += 1
    console.print(f"Copied {count} message(s) of {user} into recall memory.")


@memory_app.command("search")
def memory_search(
    words: str, user: Annotated[str, typer.Option("--user", "-u", help="User ID")]
) -> None:
    """Search everything one user and the agents said, across all threads."""
    settings = get_settings()
    recall = RecallMemory(settings.redis_url, settings.recall_ttl_days)
    table = Table(title=f"Recall memory of {user}: {words}")
    for column in ("Day", "Thread", "#", "Role", "Message"):
        table.add_column(column)
    for hit in recall.search(user, words):
        table.add_row(hit.day, hit.thread_id, str(hit.seq), hit.role, hit.content[:120])
    console.print(table)


@memory_app.command("archive")
def memory_archive(
    older_than_days: Annotated[
        int | None, typer.Option(help="Archive messages older than this many days")
    ] = None,
) -> None:
    """Move old messages from recall memory (Redis) into the Parquet archive."""
    settings = get_settings()
    days = settings.archive_after_days if older_than_days is None else older_than_days
    recall = RecallMemory(settings.redis_url, settings.recall_ttl_days)
    moved, path = move_to_archive(recall, ArchiveMemory(settings.archive_dir), days)
    if path is None:
        console.print(f"No messages older than {days} days in recall memory.")
        return
    console.print(f"Archived {moved} message(s) older than {days} days into {path.as_posix()}")


@memory_app.command("search-archive")
def memory_search_archive(
    keyword: str,
    user: Annotated[str, typer.Option("--user", "-u", help="User ID")],
    since: Annotated[datetime | None, typer.Option(formats=["%Y-%m-%d"])] = None,
    until: Annotated[datetime | None, typer.Option(formats=["%Y-%m-%d"])] = None,
) -> None:
    """Search one user's archived messages for a keyword, optionally inside a date range."""
    archive = ArchiveMemory(get_settings().archive_dir)
    hits = archive.search(
        user, keyword, since.date() if since else None, until.date() if until else None
    )
    table = Table(title=f"Archive of {user}: {keyword}")
    for column in ("Day", "Thread", "#", "Role", "Hits", "Message"):
        table.add_column(column)
    for hit in hits:
        day = datetime.fromtimestamp(hit["ts"], UTC).date().isoformat()
        table.add_row(
            day, hit["thread_id"], str(hit["seq"]), hit["role"], str(hit["hits"]), hit["content"]
        )
    console.print(table)


@memory_app.command("ingest")
def memory_ingest(
    store: Annotated[str | None, typer.Option(help="chroma or pinecone")] = None,
) -> None:
    """Chunk the company documents, embed them and save them in a vector database."""
    settings = get_settings()
    chunks = load_chunks(settings.docs_dir, settings.chunk_size, settings.chunk_overlap)
    target = make_store(settings, store)
    count = ingest(chunks, Embedder(settings), target)
    sources = len({chunk.metadata["source"] for chunk in chunks})
    console.print(f"Stored {count} chunks from {sources} documents in {target.name}.")


@memory_app.command("ask-docs")
def memory_ask_docs(
    question: str,
    store: Annotated[str | None, typer.Option(help="chroma or pinecone")] = None,
    customer: Annotated[str | None, typer.Option(help="Only notes about this customer")] = None,
    sentiment: Annotated[str | None, typer.Option(help="positive, negative or neutral")] = None,
    k: Annotated[int, typer.Option(min=1, max=20, help="How many chunks to show")] = 4,
) -> None:
    """Find the document chunks closest in meaning to a question."""
    settings = get_settings()
    filters = (("customer", customer), ("sentiment", sentiment))
    where = {key: value for key, value in filters if value}
    vector = Embedder(settings).embed_query(question)
    hits = make_store(settings, store).query(vector, k, where)
    table = Table(title=f"Closest chunks: {question}")
    for column in ("Similarity", "Source", "Section", "Sentiment", "Text"):
        table.add_column(column)
    for hit in hits:
        text = hit.text.split("\n", 1)[-1][:110]
        meta = hit.metadata
        table.add_row(
            f"{hit.similarity:.3f}", meta["source"], meta["section"], meta["sentiment"], text
        )
    console.print(table)


@memory_app.command("retrieve")
def memory_retrieve(question: str) -> None:
    """Run the full retrieval with its quality bar and show what passed and what was dropped."""
    result = make_retriever(get_settings()).retrieve(question)
    console.print(
        f"{result.candidates} candidates, {result.dropped_by_similarity} below the similarity "
        f"threshold, {result.dropped_by_rerank} dropped by the reranker."
    )
    if not result.hits:
        console.print("[yellow]Nothing is relevant enough. The agent will say it doesn't know.[/]")
        return
    table = Table(title=f"Passages for: {question}")
    for column in ("Rerank score", "Similarity", "Source / section", "Text"):
        table.add_column(column)
    for item in result.hits:
        meta = item.hit.metadata
        table.add_row(
            f"{item.rerank_score:.2f}",
            f"{item.hit.similarity:.3f}",
            f"{meta['source']} / {meta['section']}",
            item.hit.text.split("\n", 1)[-1][:100],
        )
    console.print(table)


@memory_app.command("graph-build")
def memory_graph_build() -> None:
    """Build the knowledge graph from the records, known names and the team notes."""
    settings = get_settings()
    seed_dir = settings.data_dir / "seed"
    entities = json.loads((seed_dir / "entities.json").read_text(encoding="utf-8"))
    notes = (seed_dir / "team_notes.md").read_text(encoding="utf-8")
    with console.status("Reading the team notes..."):
        graph, extracted = build_graph(
            settings.graph_path, SeedData(settings.data_dir), entities, notes, LLM(settings)
        )
    console.print(
        f"Knowledge graph: {graph.graph.number_of_nodes()} entities, "
        f"{graph.graph.number_of_edges()} facts ({extracted} read from the team notes)."
    )


@memory_app.command("who")
def memory_who(name: str) -> None:
    """Resolve a name to one entity and show its facts and second-degree connections."""
    graph = KnowledgeGraph(get_settings().graph_path)
    node = graph.resolve(name)
    if node is None:
        console.print(f"[red]{name!r} is not in the knowledge graph.[/]")
        raise typer.Exit(code=1)
    console.print(f"[bold]{name!r}[/] → {graph.name(node)} ({node})")
    console.print(Panel("\n".join(graph.facts_about(node)), title="Facts"))
    console.print(Panel("\n".join(graph.second_degree(node)), title="Second-degree connections"))


def show_summary(stored: StoredSummary) -> None:
    lines = [stored.content.summary, ""]
    lines += [f"- {fact.claim} (#{fact.source_seq})" for fact in stored.content.facts]
    title = f"Summary v{stored.version} of {stored.thread_id}, drift {stored.drift:.0%}"
    console.print(Panel("\n".join(lines), title=title))


def owned_records(settings: Settings, thread: str, user: str) -> list[dict[str, Any]]:
    """The raw messages of a thread, after checking that it belongs to the user."""
    sessions = SessionStore(settings.state_db)
    try:
        sessions.open_thread(user, thread)
    except (ThreadAccessError, ValueError) as error:
        console.print(f"[red]{error}[/]")
        raise typer.Exit(code=1) from None
    return sessions.records(thread)


@memory_app.command("summarize")
def memory_summarize(
    thread: str, user: Annotated[str, typer.Option("--user", "-u", help="User ID")]
) -> None:
    """Summarise a thread from its raw messages; every fact cites its source message."""
    settings = get_settings()
    records = owned_records(settings, thread, user)
    store = SummaryStore(settings.state_db)
    stored, result = summarize_thread(LLM(settings), store, thread, records)
    show_summary(stored)
    for claim in result.unsupported:
        console.print(f"[yellow]Not supported by its source: {claim}[/]")


@memory_app.command("audit")
def memory_audit(
    thread: str, user: Annotated[str, typer.Option("--user", "-u", help="User ID")]
) -> None:
    """Fact-check a thread's latest summary against the raw messages; rebuild it on drift."""
    settings = get_settings()
    records = owned_records(settings, thread, user)
    store = SummaryStore(settings.state_db)
    result, fresh = audit_and_reanchor(LLM(settings), store, thread, records, settings.max_drift)
    console.print(f"Drift: {result.drift:.0%} (limit {settings.max_drift:.0%})")
    for claim in result.unsupported:
        console.print(f"[red]Not supported by its source: {claim}[/]")
    if fresh is not None:
        console.print("[bold]Re-anchored:[/] a new summary was written from the raw messages.")
        show_summary(fresh)


@board_app.command("show")
def board_show(
    namespace: Annotated[str | None, typer.Option(help="Only this section")] = None,
) -> None:
    """Show the notes on the team blackboard."""
    table = Table(title="Team blackboard")
    for column in ("Section", "Note", "Version", "Author", "Updated (UTC)", "Text"):
        table.add_column(column)
    for note in Blackboard(get_settings().redis_url).read(namespace):
        table.add_row(
            note.namespace, note.key, str(note.version), note.author, note.updated_at, note.value
        )
    console.print(table)


@board_app.command("watch")
def board_watch() -> None:
    """Show every new note the moment an agent writes it (stop with Ctrl+C)."""

    def show(note: Note) -> None:
        console.print(
            f"[bold green]{note.namespace}/{note.key}[/] v{note.version} "
            f"by {note.author}: {note.value}"
        )

    console.print("Watching the blackboard. Press Ctrl+C to stop.")
    try:
        Blackboard(get_settings().redis_url).watch(show)
    except KeyboardInterrupt:
        console.print("Stopped watching.")


@app.command()
def trace(run_id: str) -> None:
    """Show a saved run: the agent's thoughts next to its actions and their results."""
    path = get_settings().traces_dir / f"{run_id}.jsonl"
    if not path.is_file():
        console.print(f"[red]No trace {path}[/]")
        raise typer.Exit(code=1)
    table = Table(title=f"Trace {run_id}", show_lines=True)
    for column in ("Step", "Monologue (thought)", "Action and result"):
        table.add_column(column)
    for record in read_trace(path):
        if record["kind"] == "model":
            action = record["action"] or "final answer"
            detail = json.dumps(record["action_input"]) if record["action"] else ""
            table.add_row(str(record["step"]), record["monologue"], f"{action} {detail}")
        else:
            table.add_row("", "", f"{record['kind']}: {record['text'][:300]}")
    console.print(table)


@approvals_app.command("list")
def approvals_list() -> None:
    """Show the actions waiting for a human decision."""
    table = Table(title="Waiting for approval")
    for column in ("Approval", "Created (UTC)", "Agent", "Action", "Input"):
        table.add_column(column)
    for item in ApprovalStore(get_settings().state_db).pending():
        table.add_row(
            item.approval_id, item.created_at, item.profile, item.action, str(item.action_input)
        )
    console.print(table)


def decide(approval_id: str, approved: bool, reason: str, changes: dict[str, str]) -> None:
    settings = get_settings()
    store = ApprovalStore(settings.state_db)
    try:
        approval = store.decide(approval_id, approved, reason, changes)
    except (KeyError, ValueError) as error:
        console.print(f"[red]{error.args[0]}[/]")
        raise typer.Exit(code=1) from None
    console.print(f"[bold]{approval.approval_id}[/] is now [bold]{approval.status}[/].")
    agent, recorder = make_agent(settings, approval.profile)
    finish(agent, recorder, lambda: agent.resume(approval))


@approvals_app.command("approve")
def approvals_approve(
    approval_id: str,
    change: Annotated[
        list[str] | None, typer.Option("--set", help="Change an input before approving: key=value")
    ] = None,
) -> None:
    """Approve a waiting action (optionally with changed inputs) and resume the agent."""
    changes = dict(item.split("=", 1) for item in change or [])
    decide(approval_id, True, "", changes)


@approvals_app.command("reject")
def approvals_reject(
    approval_id: str,
    reason: Annotated[str, typer.Option("--reason", help="Why the action is rejected")] = "",
) -> None:
    """Reject a waiting action and let the agent explain it to the user."""
    decide(approval_id, False, reason, {})


@app.command()
def bookings() -> None:
    """List the carrier bookings made so far."""
    table = Table(title="Bookings")
    for column in ("Shipment", "Carrier", "Booked at (UTC)"):
        table.add_column(column)
    with open_db(get_settings().state_db) as db:
        for row in db.execute("SELECT * FROM bookings ORDER BY booked_at"):
            table.add_row(row["shipment_id"], row["carrier_id"], row["booked_at"])
    console.print(table)


@app.command()
def serve() -> None:
    """Start the JSON-RPC 2.0 server at http://<api_host>:<api_port>/rpc."""
    settings = get_settings()
    uvicorn.run(
        "sovereign_hq.api:create_app", factory=True, host=settings.api_host, port=settings.api_port
    )


@mcp_app.command("servers")
def mcp_servers() -> None:
    """List the MCP servers of the headquarters."""
    table = Table(title="MCP servers")
    table.add_column("Name")
    table.add_column("Module")
    for name, module in sorted(SERVERS.items()):
        table.add_row(name, module)
    console.print(table)


@mcp_app.command("serve")
def mcp_serve(
    name: str,
    transport: Annotated[str, typer.Option(help="stdio (local) or http (network)")] = "stdio",
) -> None:
    """Run one MCP server for a host: over stdio (the default) or Streamable HTTP."""
    settings = get_settings()
    try:
        server = load_server(name, settings)
    except KeyError as error:
        error_console.print(f"[red]{error.args[0]}[/]")
        raise typer.Exit(code=2) from None
    if transport == "stdio":
        server.run("stdio")  # nothing else may print to the screen in this mode
        return
    if transport != "http":
        error_console.print("[red]--transport must be stdio or http.[/]")
        raise typer.Exit(code=2)
    url = f"http://{settings.mcp_host}:{settings.mcp_port}{MCP_PATH}"
    console.print(f"Serving {server.name} at {url} (bearer token required). Ctrl+C stops.")
    try:
        token = settings.mcp_token.get_secret_value()
        serve_http(server, token, settings.mcp_host, settings.mcp_port)
    except ValueError as error:
        error_console.print(f"[red]{error}[/]")
        raise typer.Exit(code=1) from None


@mcp_app.command("remote")
def mcp_remote(
    url: str,
    token: Annotated[str | None, typer.Option(help="Bearer token (default: SHQ_MCP_TOKEN)")] = None,
) -> None:
    """Connect to an MCP server over Streamable HTTP and list its tools."""
    secret = token if token is not None else get_settings().mcp_token.get_secret_value()
    try:
        remote = connect_remote(url, secret)
    except Exception:  # the network, the server or the token: say so plainly
        console.print(f"[red]Could not connect to {url}. Check the address and the token.[/]")
        raise typer.Exit(code=1) from None
    console.print(f"Connected to [bold]{remote.server_name}[/], protocol {remote.protocol_version}")
    console.print(f"Tools: {', '.join(remote.tools) or '(none)'}")


@mcp_app.command("prompt")
def mcp_prompt(
    server: str,
    name: str,
    arg: Annotated[list[str] | None, typer.Option("--arg", "-a", help="key=value")] = None,
    run: Annotated[bool, typer.Option(help="Send the prompt to the local model")] = False,
) -> None:
    """Fetch a prompt template from one of our MCP servers, and optionally run it."""
    settings = get_settings()
    try:
        messages = get_prompt_messages(load_server(server, settings), name, parse_pairs(arg or []))
    except MCPError as error:
        console.print(f"[red]{error.message}[/]")
        raise typer.Exit(code=1) from None
    except (KeyError, ValueError) as error:
        console.print(f"[red]{error.args[0]}[/]")
        raise typer.Exit(code=1) from None
    for message in messages:
        console.print(Panel(message["content"], title=message["role"], border_style="cyan"))
    if run:
        reply = LLM(settings).chat(messages)
        console.print(Panel(reply.text, title="model", border_style="yellow"))


@mcp_app.command("tools")
def mcp_tools(
    sequential: Annotated[bool, typer.Option(help="Start the servers one by one")] = False,
) -> None:
    """Start every MCP server, merge all their tools into one list and show it."""

    async def run() -> Aggregator:
        async with Aggregator(sorted(SERVERS), stdio_params, parallel=not sequential) as hub:
            return hub

    hub = asyncio.run(run())
    how = "one by one" if sequential else "in parallel"
    console.print(f"Started {len(hub.clients)} servers {how} in {hub.startup_seconds:.1f} s.")
    table = Table(title=f"{len(hub.registry)} tools from one client")
    for column in ("Tool", "Server", "Description"):
        table.add_column(column)
    for name, route in sorted(hub.registry.items()):
        table.add_row(name, route.server, route.description)
    console.print(table)
    for name, problem in hub.failed.items():
        console.print(f"[yellow]{name} did not start: {problem}[/]")


@mcp_app.command("call")
def mcp_call(
    tool: str,
    arg: Annotated[list[str] | None, typer.Option("--arg", "-a", help="key=value")] = None,
) -> None:
    """Call one tool from the merged tool list of all MCP servers."""
    try:
        arguments = parse_pairs(arg or [])
    except ValueError as error:
        console.print(f"[red]{error.args[0]}[/]")
        raise typer.Exit(code=1) from None

    async def run() -> tuple[bool, str]:
        settings = get_settings()
        budget = TokenBudget(settings.token_budget, settings.price_per_1k_tokens)
        sampling = make_sampling_callback(LLM(settings, budget=budget), approve=approve_in_terminal)
        hub = Aggregator(
            sorted(SERVERS),
            stdio_params,
            elicitation_callback=ask_in_terminal,
            sampling_callback=sampling,
        )
        async with hub:
            return await hub.call(tool, arguments)

    is_error, text = asyncio.run(run())
    console.print(Panel(text, title=tool, border_style="red" if is_error else "green"))


@mcp_app.command("handshake")
def mcp_handshake(
    name: str,
    mode: Annotated[str, typer.Option(help="auto, legacy or 2026-07-28")] = "auto",
) -> None:
    """Connect to one of our servers over stdio and show what both sides agreed on."""
    if name not in SERVERS:
        console.print(f"[red]No MCP server called {name}.[/]")
        raise typer.Exit(code=2)
    result = handshake(name, mode)
    table = Table(title=f"Handshake with {name} (mode {result.mode})")
    table.add_column("Item")
    table.add_column("Value")
    table.add_row("Protocol version", result.protocol_version)
    table.add_row("Server", f"{result.server_name} {result.server_version}")
    table.add_row("Title", result.server_title)
    table.add_row("Capabilities", ", ".join(result.capabilities))
    table.add_row("Instructions", result.instructions)
    console.print(table)


def make_worker(settings: Settings, profile: str, user: str) -> Worker:
    """Turn one of our agents into a worker: a task in, its final answer out."""
    agent, _ = make_agent(settings, profile, user=user)

    def work(task: str) -> str:
        result = agent.run(task)
        if result.status == "awaiting_approval":
            return f"Paused: waiting for human approval {result.approval_id}."
        return result.answer

    return work


@team_app.command("supervise")
def team_supervise(
    request: str,
    user: Annotated[str, typer.Option("--user", "-u", help="User ID")] = "ops",
) -> None:
    """A supervisor splits the request between Dana and Omar, checks their work, asks for redos."""
    settings = get_settings()
    workers = {
        "dispatcher": (
            "Dana. Shipments, carriers, prices and bookings.",
            make_worker(settings, "dispatcher", user),
        ),
        "customs_clerk": (
            "Omar. Customs documents and checks per destination country.",
            make_worker(settings, "customs_clerk", user),
        ),
    }
    result = Supervisor(LLM(settings), workers, on_event=show_event).run(request)
    table = Table(title="Handoffs")
    for column in ("Worker", "Task", "Tries", "Accepted"):
        table.add_column(column)
    for handoff in result.handoffs:
        table.add_row(handoff.worker, handoff.task, str(handoff.attempts), str(handoff.accepted))
    console.print(table)
    console.print(Panel(result.answer, title="Supervisor's answer", border_style="green"))


DISPATCH_SKILLS = ["carrier", "book", "price", "quote"]
CUSTOMS_SKILLS = ["customs", "document", "papers", "permit"]
TRACKER_SKILLS = ["where", "status", "eta", "arrive"]


@team_app.command("network")
def team_network(
    task: str,
    key: Annotated[str, typer.Option(help="Name for what the team learns")] = "task",
    user: Annotated[str, typer.Option("--user", "-u", help="User ID")] = "ops",
) -> None:
    """No boss: peers bid for the task, hand parts to each other, then gossip what they learned."""
    settings = get_settings()
    shipments = SeedData(settings.data_dir).shipments
    peers = [
        Peer("dispatcher", DISPATCH_SKILLS, make_worker(settings, "dispatcher", user)),
        Peer("customs_clerk", CUSTOMS_SKILLS, make_worker(settings, "customs_clerk", user)),
        Peer("tracker", TRACKER_SKILLS, make_tracker(shipments)),
    ]
    network = Network(peers, on_event=show_event)
    try:
        steps = network.submit(task, key)
    except RuntimeError as error:
        console.print(f"[red]{error}[/]")
        raise typer.Exit(code=1) from None
    trail = Table(title="Who did what")
    for column in ("Step", "Peer", "Task", "Answer"):
        trail.add_column(column)
    for number, step in enumerate(steps, start=1):
        trail.add_row(str(number), step.peer, step.task, step.answer)
    console.print(trail)
    rounds = network.gossip(random.Random(42))
    known = Table(title=f"What every peer knows after {rounds} gossip round(s)")
    for column in ("Peer", "Fact", "Version", "Learned from"):
        known.add_column(column)
    for peer in network.peers.values():
        for fact_key, fact in sorted(peer.knowledge.items()):
            known.add_row(peer.name, fact_key, str(fact.version), fact.origin)
    console.print(known)


@team_app.command("triad")
def team_triad(shipment_id: str) -> None:
    """Planner, builder and reviewer write a night-shift handover note for one shipment."""
    settings = get_settings()
    seed = SeedData(settings.data_dir)
    shipment = seed.shipments.get(shipment_id.strip().upper())
    if shipment is None:
        console.print(f"[red]No shipment with ID {shipment_id}.[/]")
        raise typer.Exit(code=1)
    country = shipment["destination"].split()[-1]
    facts = {"shipment": shipment, "customs_rule": seed.customs_rules.get(country)}
    request = (
        f"Write a handover note for the night shift about {shipment['shipment_id']}: "
        "what it is, where it stands, and what must happen next."
    )
    result = Triad(LLM(settings), on_event=show_event).run(request, facts, shipment["shipment_id"])
    for line in result.history:
        console.print(f"- {line}")
    colour, title = ("green", "Approved note") if result.passed else ("yellow", "Last draft")
    heading = f"{title} after {result.cycles} cycle(s)"
    console.print(Panel(result.note, title=heading, border_style=colour))


@team_app.command("reflect")
def team_reflect(
    shipment_id: str,
    judge: Annotated[bool, typer.Option(help="Ask the second model too")] = True,
) -> None:
    """Recommend a carrier with self-critique, gated by rules and a second model."""
    settings = get_settings()
    seed = SeedData(settings.data_dir)
    shipment_id = shipment_id.strip().upper()
    if shipment_id not in seed.shipments:
        console.print(f"[red]No shipment with ID {shipment_id}.[/]")
        raise typer.Exit(code=1)
    judge_llm = LLM(settings.model_copy(update={"chat_model": settings.validator_model}))
    loop = ReflectionLoop(LLM(settings), judge_llm if judge else None, seed, on_event=show_event)
    result = loop.run(shipment_id)
    table = Table(title="Attempts")
    for column in ("Try", "Carrier", "Total EUR", "Self-critique", "Validator", "Passed"):
        table.add_column(column)
    for attempt in result.attempts:
        problems = attempt.rule_problems + attempt.judge_reasons
        table.add_row(
            str(attempt.number),
            attempt.recommendation.carrier_id,
            f"{attempt.recommendation.total_eur:.2f}",
            "; ".join(attempt.self_critique) or "-",
            "; ".join(problems) or "ok",
            str(attempt.passed),
        )
    console.print(table)
    if result.passed and result.final is not None:
        console.print(Panel(result.final.reason, title="Approved", border_style="green"))
    else:
        console.print("[yellow]Patience ran out: no recommendation passed the validator.[/]")


PLANNING_TOOLS = ("find_shipment", "list_carriers", "customs_rule")


@team_app.command("plan")
def team_plan(goal: str) -> None:
    """Plan, act once, observe, re-plan: the plan is rewritten after every tool result."""
    settings = get_settings()
    everything = build_tools(SeedData(settings.data_dir), settings.state_db)
    tools = {name: everything[name] for name in PLANNING_TOOLS}
    result = InterleavedPlanner(LLM(settings), tools, on_event=show_event).run(goal)
    table = Table(title=f"{len(result.cycles)} cycle(s), {result.pivots} pivot(s)")
    for column in ("Cycle", "Plan at that moment", "Action", "Observation"):
        table.add_column(column)
    for number, cycle in enumerate(result.cycles, start=1):
        plan = " > ".join(cycle.plan) + (" (pivot)" if cycle.pivot else "")
        table.add_row(str(number), plan, cycle.action, cycle.observation[:80])
    console.print(table)
    console.print(Panel(result.answer, title="Answer", border_style="green"))


COST_WEIGHT = {"small": 0.25, "main": 1.0}  # relative price of 1,000 tokens per model size


@team_app.command("route")
def team_route(
    tasks: list[str],
    user: Annotated[str, typer.Option("--user", "-u", help="User ID")] = "ops",
) -> None:
    """Triage each task by risk and send it to the small model, the main model or the checkpoint."""
    settings = get_settings()
    small_settings = settings.model_copy(update={"chat_model": settings.small_model})
    small, _ = make_agent(small_settings, "dispatcher", user=user)
    main, _ = make_agent(settings, "dispatcher", user=user)

    def run_with(agent: ReActAgent) -> Worker:
        def work(task: str) -> str:
            result = agent.run(task)
            if result.status == "awaiting_approval":
                return f"Paused: waiting for human approval {result.approval_id}."
            return result.answer

        return work

    paths = {
        "low": ("small model", run_with(small)),
        "medium": ("main model", run_with(main)),
        "high": ("main model + approval", run_with(main)),
    }
    known = set(SeedData(settings.data_dir).shipments)
    router = Router(paths, known, on_event=show_event)  # type: ignore[arg-type]
    table = Table(title="Routing")
    for column in ("Task", "Risk", "Path", "Answer"):
        table.add_column(column)
    for task in tasks:
        routed = router.handle(task)
        table.add_row(routed.task, routed.risk, routed.path, routed.answer[:90])
    console.print(table)
    used = {"small": small.llm.budget.used, "main": main.llm.budget.used}
    actual = sum(used[size] / 1000 * COST_WEIGHT[size] for size in used)
    all_main = sum(used.values()) / 1000 * COST_WEIGHT["main"]
    saving = 100 * (1 - actual / all_main) if all_main else 0.0
    console.print(
        f"Tokens: small {used['small']}, main {used['main']}. "
        f"Cost units: {actual:.2f} instead of {all_main:.2f} with the main model only "
        f"({saving:.0f}% saved)."
    )


@team_app.command("vote")
def team_vote(shipment_id: str) -> None:
    """Four differently tuned voters choose a carrier; majority, weighted vote and quorum."""
    settings = get_settings()
    seed = SeedData(settings.data_dir)
    shipment = seed.shipments.get(shipment_id.strip().upper())
    if shipment is None:
        console.print(f"[red]No shipment with ID {shipment_id}.[/]")
        raise typer.Exit(code=1)
    cold = shipment["temperature_controlled"] == "true"
    carriers = [
        c for c in seed.carriers.values() if c["temperature_controlled"] == "true" or not cold
    ]
    small = settings.model_copy(update={"chat_model": settings.small_model})
    voters = [
        Voter("reliability", LLM(settings, PRESETS["logic"]), "On-time record matters most."),
        Voter("cost", LLM(settings, PRESETS["balanced"]), "A low price matters most."),
        Voter("safety", LLM(small, PRESETS["logic"]), "Cargo safety matters most.", 0.5),
        Voter("generalist", LLM(settings, PRESETS["creative"]), "Weigh everything."),
    ]
    question = f"Which carrier should take {shipment['shipment_id']}?"
    facts = {"shipment": shipment, "carriers": carriers}
    decision = Ensemble(voters).decide(question, facts, {c["carrier_id"] for c in carriers})
    table = Table(title="Ballots")
    for column in ("Voter", "Choice", "Confidence", "Reason"):
        table.add_column(column)
    for name, ballot in decision.ballots.items():
        table.add_row(name, ballot.choice, f"{ballot.confidence:.2f}", ballot.reason)
    for name, problem in decision.spoiled.items():
        table.add_row(name, "[red]spoiled[/]", "-", problem)
    console.print(table)
    console.print(f"Majority: {decision.majority or 'tie'}")
    console.print(f"Weighted: {decision.weighted} with {decision.weighted_share:.0%} of the weight")
    if decision.quorum_reached:
        console.print(f"[green]Quorum reached: {decision.weighted}.[/]")
    else:
        console.print("[yellow]No quorum: a human should decide.[/]")


SWARM_ROLES = [
    "Dana, dispatcher: choose carriers.",
    "Omar, customs clerk: list documents.",
    "Lina, tracker: report positions.",
    "Sam, finance: check costs.",
]


@team_app.command("cache")
def team_cache(shipment_id: str = "SHP-1003") -> None:
    """Measure how much prompt work Ollama reuses when swarm prompts share their start."""
    settings = get_settings()
    seed = SeedData(settings.data_dir)
    shipment = seed.shipments.get(shipment_id.strip().upper())
    if shipment is None:
        console.print(f"[red]No shipment with ID {shipment_id}.[/]")
        raise typer.Exit(code=1)
    facts = {"shipment": shipment, "carriers": list(seed.carriers.values())}
    llm = LLM(settings)
    table = Table(title="Prompt work per swarm member")
    for column in ("Layout", "Member", "Prompt tokens", "Processed", "Reused", "Prompt ms"):
        table.add_column(column)
    for layout in ("role-first", "shared-first"):
        for stat in measure_swarm(llm, layout, SWARM_ROLES, facts):
            table.add_row(
                layout,
                stat.role.split(",")[0],
                str(stat.prompt_tokens),
                str(stat.processed_tokens),
                f"{stat.reused_pct:.0f}%",
                f"{stat.prompt_ms:.0f}",
            )
    console.print(table)


@team_app.command("parallel")
def team_parallel(shipment_id: str) -> None:
    """Three reasoning branches work at once, sync on a heartbeat, and merge what they find."""
    settings = get_settings()
    seed = SeedData(settings.data_dir)
    shipment = seed.shipments.get(shipment_id.strip().upper())
    if shipment is None:
        console.print(f"[red]No shipment with ID {shipment_id}.[/]")
        raise typer.Exit(code=1)
    country = shipment["destination"].split()[-1]
    facts = {
        "shipment": shipment,
        "carriers": list(seed.carriers.values()),
        "customs_rule": seed.customs_rules.get(country),
    }
    steps = ["Give your first findings.", "Refine them using what the others found."]
    llm = LLM(settings)
    outlooks = {
        "route": "You choose the carrier (key carrier).",
        "customs": "You list the documents (key documents).",
        "risk": "You judge the risks (key risk) and also name a carrier (key carrier).",
    }
    branches = [
        Branch(name, steps, make_branch_worker(llm, outlook, facts))
        for name, outlook in outlooks.items()
    ]
    session = ParallelSession(branches, SharedBoard(), beat_seconds=0.5)
    asyncio.run(session.run())
    for line in session.log:
        console.print(f"- {line}")
    table = Table(title=f"Merged findings after {session.beats} heartbeat(s)")
    for column in ("Key", "Value", "Sources", "Conflicts"):
        table.add_column(column)
    for key, entry in session.board.entries.items():
        sources, conflicts = ", ".join(entry.sources), "; ".join(entry.conflicts)
        table.add_row(key, entry.finding.value, sources, conflicts)
    console.print(table)


@team_app.command("locks")
def team_locks(
    agents: Annotated[int, typer.Option(min=2, max=50, help="How many agents at once")] = 12,
    lock: Annotated[bool, typer.Option(help="Use the lock manager")] = True,
) -> None:
    """Many agents take a pallet slot on CAR-04 at the same time, with or without locks."""
    client = redis.Redis.from_url(get_settings().redis_url, decode_responses=True, protocol=2)
    record, start = "shq:capacity:CAR-04:2026-11-20", 40
    client.set(record, start)
    locks = LockManager(client) if lock else None
    threads = [
        threading.Thread(target=book_slots, args=(client, locks, f"agent-{n}", record))
        for n in range(agents)
    ]
    began = time.perf_counter()
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    seconds = time.perf_counter() - began
    free = int(client.get(record))
    lost = free - (start - agents)
    colour = "green" if lost == 0 else "red"
    console.print(
        f"[{colour}]{agents} agents, {'with' if lock else 'without'} locks: "
        f"{free} slots left, expected {start - agents}, lost updates: {lost} ({seconds:.2f} s)[/]"
    )
    for line in (locks or LockManager(client)).watchdog():
        console.print(f"- watchdog: {line}")


@app.command()
def profiles() -> None:
    """List the agents' personnel files."""
    table = Table(title="Personnel files")
    table.add_column("Name")
    table.add_column("Role")
    table.add_column("Allowed tools")
    for item in list_profiles(get_settings().profiles_dir):
        table.add_row(item.name, item.role, ", ".join(item.allowed_tools))
    console.print(table)


@app.command()
def brief(shipment_id: str) -> None:
    """Write a structured brief (validated JSON) about one shipment."""
    settings = get_settings()
    shipment = SeedData(settings.data_dir).shipments.get(shipment_id.strip().upper())
    if shipment is None:
        console.print(f"[red]No shipment with ID {shipment_id}.[/]")
        raise typer.Exit(code=1)
    try:
        report = write_brief(LLM(settings), shipment, on_repair=lambda p: show_event("repair", p))
    except StructuredOutputError as error:
        console.print(f"[red]{error}[/]")
        raise typer.Exit(code=1) from None
    console.print_json(report.model_dump_json())
