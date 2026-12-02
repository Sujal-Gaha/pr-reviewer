"""Typer/Rich CLI interface for AI Pull Request Reviewer."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Annotated, Any, cast

import httpx
import typer
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command
from rich import box
from rich.console import Console
from rich.table import Table

from pr_reviewer import __version__
from pr_reviewer.cli.formatter import (
    format_markdown_report,
    prompt_human_approval,
    render_diff_snippets,
    render_findings_table,
    render_summary_panel,
)
from pr_reviewer.config import get_settings
from pr_reviewer.engine.graph import compile_reviewer_graph
from pr_reviewer.engine.state import ReviewerState
from pr_reviewer.llm.fake import FakeReviewerModel
from pr_reviewer.llm.ollama import OllamaReviewerModel
from pr_reviewer.llm.protocol import ReviewerModel
from pr_reviewer.schemas.review import ReviewAdvanceCommand

app = typer.Typer(
    name="pr-reviewer",
    help="AI Pull Request Reviewer: Parallel specialist review engine for git diffs.",
    no_args_is_help=True,
)
console = Console()


def _resolve_reviewer_model(model_name: str, use_fake: bool) -> ReviewerModel:
    """Instantiate the requested ReviewerModel implementation."""
    if use_fake or model_name.strip().lower() == "fake":
        return FakeReviewerModel()
    elif model_name.strip().lower() == "ollama":
        return OllamaReviewerModel()
    else:
        raise typer.BadParameter(f"Unsupported model backend: '{model_name}'. Choose 'fake' or 'ollama'.")


def _read_diff_input(target: str | None) -> tuple[str, str]:
    """Read diff text from stdin, file, or git revision range. Returns (diff_text, source_type)."""
    # 1. Piped or explicit stdin
    if target == "-" or (target is None and not sys.stdin.isatty()):
        diff_text = sys.stdin.read()
        return diff_text, "local_diff"

    if target is None:
        console.print(
            "[bold red]Error: No diff input provided. Specify a file path, git revision range, or '-' to read from stdin.[/bold red]"
        )
        raise typer.Exit(code=1)

    # 2. Local diff file path
    target_path = Path(target)
    if target_path.is_file():
        return target_path.read_text(encoding="utf-8"), "local_diff"

    # 3. Git commit or revision range
    try:
        git_res = subprocess.run(
            ["git", "diff", target],
            capture_output=True,
            text=True,
            check=True,
        )
        return git_res.stdout, "git_range"
    except (subprocess.CalledProcessError, FileNotFoundError) as exc:
        console.print(
            f"[bold red]Error: Target '{target}' is not an existing file or valid git revision range: {exc}[/bold red]"
        )
        raise typer.Exit(code=1) from exc


def _emit_output(
    state: dict[str, Any],
    output_format: str,
    output_file: Path | None,
    out_console: Console,
) -> None:
    """Format and write review output according to requested format."""
    summary = state.get("review_summary", {})
    findings = state.get("deduplicated_findings", [])

    if output_format == "markdown":
        md = format_markdown_report(summary, findings)
        if output_file:
            output_file.parent.mkdir(parents=True, exist_ok=True)
            output_file.write_text(md, encoding="utf-8")
            out_console.print(f"[bold green]Report exported to Markdown:[/bold green] {output_file}")
        else:
            out_console.print(md)
    elif output_format == "json":
        json_data = json.dumps(state, indent=2, default=str)
        if output_file:
            output_file.parent.mkdir(parents=True, exist_ok=True)
            output_file.write_text(json_data, encoding="utf-8")
            out_console.print(f"[bold green]Report exported to JSON:[/bold green] {output_file}")
        else:
            out_console.print(json_data)
    else:  # terminal
        out_console.print(render_summary_panel(summary))
        out_console.print(render_findings_table(findings))
        if findings:
            render_diff_snippets(findings, console=out_console)

        action_results = state.get("external_action_results", [])
        if action_results:
            out_console.print("\n[bold]External Action Results:[/bold]")
            for act in action_results:
                status_color = "green" if act.get("status") == "completed" else "yellow"
                out_console.print(
                    f"  • {act.get('action')}: [{status_color}]{act.get('status')}[/{status_color}] - {act.get('details')}"
                )

        if output_file:
            md = format_markdown_report(summary, findings)
            output_file.parent.mkdir(parents=True, exist_ok=True)
            output_file.write_text(md, encoding="utf-8")
            out_console.print(f"\n[bold green]Report exported to Markdown:[/bold green] {output_file}")


async def _run_review_async(
    diff_text: str,
    source_type: str,
    active_checkpoint: str,
    active_thread_id: str,
    reviewer_model: ReviewerModel,
    interactive: bool,
    auto_approve: bool,
) -> tuple[dict[str, Any], bool]:
    """Run review graph until completion or pause at human gate.

    Returns (state, is_paused).
    """
    async with AsyncSqliteSaver.from_conn_string(active_checkpoint) as checkpointer:
        await checkpointer.setup()

        graph = compile_reviewer_graph(checkpointer=checkpointer, model=reviewer_model)
        config: RunnableConfig = {"configurable": {"thread_id": active_thread_id}}

        initial_state: ReviewerState = {
            "raw_diff": diff_text,
            "review_id": active_thread_id,
            "source_type": cast(Any, source_type),
        }

        # Run graph until completion or interrupt
        raw_res = await graph.ainvoke(initial_state, config=config)
        state = cast(dict[str, Any], raw_res)

        if "__interrupt__" in state:
            summary = state.get("review_summary", {})
            findings = state.get("deduplicated_findings", [])

            if auto_approve:
                console.print("[dim]Auto-approving human review gate...[/dim]")
                advance_cmd = ReviewAdvanceCommand(
                    action="approve",
                    approved_actions=["export_markdown"],
                )
                resumed = await graph.ainvoke(Command[Any](resume=advance_cmd), config=config)
                return cast(dict[str, Any], resumed), False
            elif interactive:
                console.print(render_summary_panel(summary))
                console.print(render_findings_table(findings))
                advance_cmd = prompt_human_approval(summary, findings, console=console)
                resumed = await graph.ainvoke(Command[Any](resume=advance_cmd), config=config)
                return cast(dict[str, Any], resumed), False
            else:
                # Default Non-Interactive: pause safely at gate
                return state, True

        return state, False


async def _run_resume_async(
    thread_id: str,
    advance_cmd: ReviewAdvanceCommand,
    active_checkpoint: str,
    reviewer_model: ReviewerModel,
) -> dict[str, Any]:
    """Resume execution of paused review session from SQLite checkpoint."""
    async with AsyncSqliteSaver.from_conn_string(active_checkpoint) as checkpointer:
        await checkpointer.setup()

        graph = compile_reviewer_graph(checkpointer=checkpointer, model=reviewer_model)
        config: RunnableConfig = {"configurable": {"thread_id": thread_id}}

        current_snapshot = await graph.aget_state(config)
        if not current_snapshot.values:
            console.print(f"[bold red]Error: No session found for thread ID '{thread_id}'.[/bold red]")
            raise typer.Exit(code=1)

        if not current_snapshot.next:
            console.print(f"[yellow]Notice: Session '{thread_id}' is already completed.[/yellow]")
            return cast(dict[str, Any], current_snapshot.values)

        resumed = await graph.ainvoke(Command[Any](resume=advance_cmd), config=config)
        return cast(dict[str, Any], resumed)


@app.command()
def review(
    target: Annotated[
        str | None,
        typer.Argument(help="Path to a diff file, Git revision range (e.g. HEAD~1), or '-' for stdin"),
    ] = None,
    model: Annotated[
        str,
        typer.Option("--model", "-m", help="LLM backend model ('fake' or 'ollama')"),
    ] = "fake",
    fake: Annotated[
        bool,
        typer.Option("--fake", help="Use deterministic FakeReviewerModel without Ollama"),
    ] = False,
    output: Annotated[
        str,
        typer.Option("--output", help="Output format: 'terminal', 'markdown', or 'json'"),
    ] = "terminal",
    output_file: Annotated[
        Path | None,
        typer.Option("--output-file", "-o", help="Write review report to file"),
    ] = None,
    checkpoint_path: Annotated[
        str | None,
        typer.Option("--checkpoint-path", help="SQLite checkpoint database path"),
    ] = None,
    thread_id: Annotated[
        str | None,
        typer.Option("--thread-id", help="Explicit thread ID for session checkpointing"),
    ] = None,
    interactive: Annotated[
        bool,
        typer.Option("--interactive", "-i", help="Prompt for approval at human gate in terminal"),
    ] = False,
    auto_approve: Annotated[
        bool,
        typer.Option(
            "--auto-approve",
            help="Automatically approve human approval gate and resume",
        ),
    ] = False,
) -> None:
    """Analyze a diff and produce a structured review report."""
    diff_text, source_type = _read_diff_input(target)

    settings = get_settings()
    active_thread_id = thread_id or uuid.uuid4().hex[:8]
    active_checkpoint = checkpoint_path or settings.checkpoint_path

    # Synchronously ensure checkpoint directory exists
    Path(active_checkpoint).parent.mkdir(parents=True, exist_ok=True)
    reviewer_model = _resolve_reviewer_model(model, fake)

    console.print("[bold cyan]Starting PR Review session...[/bold cyan]")
    console.print(f"[bold]Thread ID:[/bold] [bold green]{active_thread_id}[/bold green]")
    console.print(f"[dim]Checkpoint database: {active_checkpoint}[/dim]")

    state, is_paused = asyncio.run(
        _run_review_async(
            diff_text=diff_text,
            source_type=source_type,
            active_checkpoint=active_checkpoint,
            active_thread_id=active_thread_id,
            reviewer_model=reviewer_model,
            interactive=interactive,
            auto_approve=auto_approve,
        )
    )

    _emit_output(state, output.lower(), output_file, console)

    if is_paused:
        console.print("\n[bold yellow]Review execution paused at Human Approval Gate.[/bold yellow]")
        console.print(
            f"To resume and approve external actions, run:\n"
            f"  [bold green]pr-reviewer resume {active_thread_id} --action approve[/bold green]"
        )


@app.command()
def resume(
    thread_id: Annotated[
        str,
        typer.Argument(help="Thread ID / Review ID of paused session to resume"),
    ],
    action: Annotated[
        str,
        typer.Option("--action", "-a", help="Approval action: 'approve', 'reject', or 'modify'"),
    ] = "approve",
    approved_action: Annotated[
        list[str] | None,
        typer.Option(
            "--approved-action",
            "--approved-actions",
            help="Allowed external action (repeatable, e.g. --approved-action export_markdown)",
        ),
    ] = None,
    feedback: Annotated[
        str | None,
        typer.Option("--feedback", help="Feedback notes or reason for rejection/modification"),
    ] = None,
    checkpoint_path: Annotated[
        str | None,
        typer.Option("--checkpoint-path", help="SQLite checkpoint database path"),
    ] = None,
    model: Annotated[
        str,
        typer.Option("--model", "-m", help="LLM backend model ('fake' or 'ollama')"),
    ] = "fake",
    output: Annotated[
        str,
        typer.Option("--output", help="Output format: 'terminal', 'markdown', or 'json'"),
    ] = "terminal",
    output_file: Annotated[
        Path | None,
        typer.Option("--output-file", "-o", help="Write report to file"),
    ] = None,
) -> None:
    """Resume a paused review session from a checkpoint database."""
    settings = get_settings()
    active_checkpoint = checkpoint_path or settings.checkpoint_path

    if not Path(active_checkpoint).exists():
        console.print(f"[bold red]Error: Checkpoint database '{active_checkpoint}' does not exist.[/bold red]")
        raise typer.Exit(code=1)

    reviewer_model = _resolve_reviewer_model(model, use_fake=False)
    actions = approved_action or ["export_markdown"]

    norm_action = action.strip().lower()
    if norm_action not in ("approve", "reject", "modify"):
        raise typer.BadParameter(f"Invalid action '{action}'. Choose 'approve', 'reject', or 'modify'.")

    advance_cmd = ReviewAdvanceCommand(
        action=cast(Any, norm_action),
        approved_actions=actions,
        feedback=feedback,
    )

    console.print(f"[bold cyan]Resuming review session:[/bold cyan] {thread_id}")

    final_state = asyncio.run(
        _run_resume_async(
            thread_id=thread_id,
            advance_cmd=advance_cmd,
            active_checkpoint=active_checkpoint,
            reviewer_model=reviewer_model,
        )
    )

    console.print(f"[bold green]Session {thread_id} resumed with action '{norm_action}'.[/bold green]")
    _emit_output(final_state, output.lower(), output_file, console)


@app.command(name="check-health")
def check_health() -> None:
    """Check connectivity to Ollama, model availability, and SQLite storage health."""
    settings = get_settings()

    table = Table(
        title="AI Pull Request Reviewer — Health Status",
        box=box.ROUNDED,
        header_style="bold magenta",
    )
    table.add_column("Component", style="cyan", width=22)
    table.add_column("Status", width=14, justify="center")
    table.add_column("Details", style="white")

    # 1. Ollama Connectivity Check
    ollama_ok = False
    try:
        resp = httpx.get(f"{settings.ollama_base_url}/api/tags", timeout=4.0)
        if resp.status_code == 200:
            data = resp.json()
            models = [m.get("name", "") for m in data.get("models", [])]
            target_model = settings.ollama_model
            model_found = any(target_model in m or m.startswith(target_model.split(":")[0]) for m in models)
            if model_found:
                table.add_row(
                    "Ollama Service",
                    "[green]OK[/green]",
                    f"Connected to {settings.ollama_base_url} (model '{target_model}' ready)",
                )
                ollama_ok = True
            else:
                table.add_row(
                    "Ollama Service",
                    "[yellow]WARNING[/yellow]",
                    f"Connected to {settings.ollama_base_url}, but model '{target_model}' not found in tags",
                )
        else:
            table.add_row(
                "Ollama Service",
                "[red]FAILED[/red]",
                f"HTTP {resp.status_code} from {settings.ollama_base_url}/api/tags",
            )
    except Exception as exc:
        table.add_row(
            "Ollama Service",
            "[red]UNREACHABLE[/red]",
            f"Cannot connect to {settings.ollama_base_url}: {exc}",
        )

    # 2. SQLite Database & Storage Check
    try:
        chk_path = Path(settings.checkpoint_path)
        chk_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(chk_path) as conn:
            conn.execute("SELECT 1")
        table.add_row(
            "SQLite Checkpointer",
            "[green]OK[/green]",
            f"Verified writable at {settings.checkpoint_path}",
        )
    except Exception as exc:
        table.add_row(
            "SQLite Checkpointer",
            "[red]FAILED[/red]",
            f"Error accessing checkpoint storage: {exc}",
        )

    # 3. Relational Database Check
    try:
        db_path = Path(settings.database_path)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(db_path) as conn:
            conn.execute("SELECT 1")
        table.add_row(
            "Relational Database",
            "[green]OK[/green]",
            f"Verified writable at {settings.database_path}",
        )
    except Exception as exc:
        table.add_row(
            "Relational Database",
            "[red]FAILED[/red]",
            f"Error accessing relational database: {exc}",
        )

    console.print(table)
    if not ollama_ok:
        console.print(
            "\n[dim yellow]Tip: For local evaluation without Ollama, use the '--fake' flag on commands or run 'pnpm demo:fake'.[/dim yellow]"
        )


@app.command()
def version() -> None:
    """Print version and exit."""
    console.print(f"pr-reviewer v{__version__}")


def main() -> None:
    app()


if __name__ == "__main__":
    main()
