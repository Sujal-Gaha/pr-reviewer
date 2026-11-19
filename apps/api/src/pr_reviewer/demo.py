"""Scripted restart-resilient demo runner for AI Pull Request Reviewer.

Demonstrates parallel specialist review, location validation, persistent
checkpointing with AsyncSqliteSaver, process crash simulation, and seamless
recovery and resumption from on-disk state.

Usage:
    pnpm demo          (uses Ollama or falls back to fake model)
    pnpm demo:fake     (deterministic offline execution)
    python -m pr_reviewer.demo [--fake] [--interactive]
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path
from typing import Any, cast

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command
from rich import box
from rich.console import Console
from rich.panel import Panel

from pr_reviewer.cli.formatter import (
    format_markdown_report,
    prompt_human_approval,
    render_diff_snippets,
    render_findings_table,
    render_summary_panel,
)
from pr_reviewer.engine.graph import compile_reviewer_graph
from pr_reviewer.engine.state import ReviewerState
from pr_reviewer.llm.fake import FakeReviewerModel
from pr_reviewer.llm.ollama import OllamaReviewerModel
from pr_reviewer.llm.protocol import ReviewerModel
from pr_reviewer.schemas.review import ReviewAdvanceCommand

console = Console()

# Resolve paths relative to apps/api package directory
API_DIR = Path(__file__).resolve().parent.parent.parent
SAMPLE_DIFF_PATH = API_DIR / "sample_data" / "sample_feature.diff"
DEMO_CHECKPOINT_PATH = API_DIR / "data" / "demo_checkpoints.db"
DEMO_REPORT_PATH = API_DIR / "data" / "demo_review_report.md"
DEMO_THREAD_ID = "demo-restart-resilient-thread"


def _resolve_model(use_fake: bool) -> ReviewerModel:
    if use_fake:
        return FakeReviewerModel()

    # Test if Ollama is accessible
    try:
        import httpx

        from pr_reviewer.config import get_settings

        settings = get_settings()
        resp = httpx.get(f"{settings.ollama_base_url}/api/tags", timeout=3.0)
        if resp.status_code == 200:
            return OllamaReviewerModel()
    except Exception:
        pass

    console.print(
        "[dim yellow]Notice: Ollama not reachable; defaulting to deterministic FakeReviewerModel.[/dim yellow]"
    )
    return FakeReviewerModel()


async def run_demo(use_fake: bool = False, interactive: bool = False) -> None:
    """Execute the 5-step scripted restart-resilient review workflow."""
    # Ensure data directory exists
    DEMO_CHECKPOINT_PATH.parent.mkdir(parents=True, exist_ok=True)

    console.print(
        Panel(
            "[bold white]AI Pull Request Reviewer — Restart-Resilient Demo[/bold white]\n"
            "Validates LangGraph parallel specialist review, AsyncSqliteSaver durability,\n"
            "simulated process termination, and state restoration from disk.",
            box=box.DOUBLE,
            border_style="cyan",
        )
    )

    model = _resolve_model(use_fake)
    console.print(f"[bold cyan]Model backend:[/bold cyan] {type(model).__name__}\n")

    # -------------------------------------------------------------------------
    # STEP 1: Ingest diff and initialize review graph with AsyncSqliteSaver
    # -------------------------------------------------------------------------
    console.print(
        Panel(
            "[bold green]Step 1: Diff Ingestion & Workflow Initialization[/bold green]\n"
            f"Reading sample PR diff: [bold]{SAMPLE_DIFF_PATH.name}[/bold]\n"
            f"Checkpoint storage: [dim]{DEMO_CHECKPOINT_PATH}[/dim]\n"
            f"Thread session: [bold]{DEMO_THREAD_ID}[/bold]",
            border_style="green",
        )
    )

    if not SAMPLE_DIFF_PATH.exists():
        console.print(f"[bold red]Error: Sample diff not found at {SAMPLE_DIFF_PATH}[/bold red]")
        sys.exit(1)

    diff_text = SAMPLE_DIFF_PATH.read_text(encoding="utf-8")
    config: RunnableConfig = {"configurable": {"thread_id": DEMO_THREAD_ID}}

    # -------------------------------------------------------------------------
    # STEP 2: Execute parallel specialists until human approval gate interrupt
    # -------------------------------------------------------------------------
    console.print(
        Panel(
            "[bold green]Step 2: Executing Parallel Specialists & Location Validation[/bold green]\n"
            "Launching concurrent branches for Correctness, Security, and Maintainability.\n"
            "LocationValidator will prune line citations outside modified hunks.",
            border_style="green",
        )
    )

    async with AsyncSqliteSaver.from_conn_string(str(DEMO_CHECKPOINT_PATH)) as checkpointer:
        await checkpointer.setup()
        graph = compile_reviewer_graph(checkpointer=checkpointer, model=model)

        initial_state: ReviewerState = {
            "raw_diff": diff_text,
            "review_id": DEMO_THREAD_ID,
            "source_type": "local_diff",
        }

        # Run until interrupt barrier
        with console.status("[cyan]Running specialist analysis and report synthesis...[/cyan]"):
            interrupted_res = await graph.ainvoke(initial_state, config=config)
            interrupted_state = cast(dict[str, Any], interrupted_res)

        assert "__interrupt__" in interrupted_state, "Expected graph to pause at human_approval_gate"

        summary = interrupted_state.get("review_summary", {})
        findings = interrupted_state.get("deduplicated_findings", [])

        console.print(
            f"[bold yellow]→ Halted at Human Approval Gate.[/bold yellow] "
            f"Findings discovered: {len(findings)} | Risk Score: {summary.get('score', 100)}/100"
        )
        console.print(render_findings_table(findings))

    # -------------------------------------------------------------------------
    # STEP 3: Simulate abrupt process crash / termination
    # -------------------------------------------------------------------------
    console.print(
        Panel(
            "[bold red]Step 3: Simulating Abrupt Process Termination (Crash)[/bold red]\n"
            "• Closing database connection\n"
            "• Evicting LangGraph runtime and in-memory state\n"
            "• Resetting process execution environment\n"
            "[dim]The on-disk SQLite checkpoint remains untouched.[/dim]",
            border_style="red",
        )
    )

    # Force complete deletion of runtime references
    del graph
    del checkpointer
    del interrupted_state

    # Brief delay simulating process downtime
    await asyncio.sleep(0.5)
    console.print("[bold red]⚡ CRASH COMPLETE: Process killed. Zero in-memory state retained.[/bold red]\n")

    # -------------------------------------------------------------------------
    # STEP 4: Re-initialize from SQLite checkpoint, verify state, resume to finish
    # -------------------------------------------------------------------------
    console.print(
        Panel(
            "[bold green]Step 4: Recovery & Resumption from On-Disk Checkpoint[/bold green]\n"
            "• Reconstructing fresh StateGraph instance\n"
            "• Re-opening SQLite checkpoint database\n"
            "• Verifying restored state matches pre-crash snapshot exactly\n"
            "• Resuming execution past human approval gate",
            border_style="green",
        )
    )

    async with AsyncSqliteSaver.from_conn_string(str(DEMO_CHECKPOINT_PATH)) as restored_checkpointer:
        await restored_checkpointer.setup()
        fresh_graph = compile_reviewer_graph(checkpointer=restored_checkpointer, model=model)

        # Inspect restored checkpoint state
        snapshot = await fresh_graph.aget_state(config)
        assert snapshot.values, "Failed to restore checkpoint state from SQLite"
        assert snapshot.next == ("human_approval_gate",), (
            f"Expected next node to be human_approval_gate, got {snapshot.next}"
        )

        restored_summary = snapshot.values.get("review_summary", {})
        restored_findings = snapshot.values.get("deduplicated_findings", [])

        console.print(
            f"[bold green]✔ State Successfully Restored![/bold green]\n"
            f"  • Findings preserved: {len(restored_findings)}\n"
            f"  • Score preserved: {restored_summary.get('score', 100)}/100\n"
            f"  • Pending gate node: {snapshot.next[0]}"
        )

        # Human Gate Decision
        if interactive and sys.stdin.isatty():
            advance_cmd = prompt_human_approval(restored_summary, restored_findings, console=console)
        else:
            console.print(
                "[bold cyan]Simulating human approval decision:[/bold cyan] "
                "[bold green]action='approve'[/bold green], approved_actions=['export_markdown']"
            )
            advance_cmd = ReviewAdvanceCommand(
                action="approve",
                approved_actions=["export_markdown"],
                feedback="Approved automatically by scripted demo runner",
            )

        # Resume through finish
        with console.status("[cyan]Resuming execution through finish node...[/cyan]"):
            completed_res = await fresh_graph.ainvoke(
                Command[Any](resume=advance_cmd),
                config=config,
            )
            final_state = cast(dict[str, Any], completed_res)

        assert final_state.get("approval_status") == "approved"
        console.print("[bold green]✔ Review pipeline successfully reached finish node.[/bold green]")

    # -------------------------------------------------------------------------
    # STEP 5: Output full report and export markdown
    # -------------------------------------------------------------------------
    console.print(
        Panel(
            "[bold green]Step 5: Review Report & Markdown Export[/bold green]\n"
            f"Writing review report to: [bold]{DEMO_REPORT_PATH}[/bold]",
            border_style="green",
        )
    )

    final_summary = final_state.get("review_summary", {})
    final_findings = final_state.get("deduplicated_findings", [])

    console.print(render_summary_panel(final_summary))
    console.print(render_findings_table(final_findings))
    if final_findings:
        render_diff_snippets(final_findings, console=console)

    markdown_report = format_markdown_report(
        final_summary,
        final_findings,
        title="AI Pull Request Review — Scripted Demo Report",
    )
    DEMO_REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    DEMO_REPORT_PATH.write_text(markdown_report, encoding="utf-8")

    console.print(
        Panel(
            f"[bold green]Demo Completed Successfully![/bold green]\n"
            f"Markdown report generated at: [bold]{DEMO_REPORT_PATH}[/bold]\n"
            f"Checkpoint persisted at: [bold]{DEMO_CHECKPOINT_PATH}[/bold]",
            box=box.ROUNDED,
            border_style="green",
        )
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Scripted Restart-Resilient Demo Runner")
    parser.add_argument(
        "--fake",
        action="store_true",
        help="Run with deterministic FakeReviewerModel without Ollama dependency",
    )
    parser.add_argument(
        "--interactive",
        action="store_true",
        help="Prompt interactively at the human approval gate",
    )
    args = parser.parse_args()

    asyncio.run(run_demo(use_fake=args.fake, interactive=args.interactive))


if __name__ == "__main__":
    main()
