"""Rich terminal output formatting and interactive human gate prompts."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from rich import box
from rich.console import Console, Group
from rich.markdown import Markdown
from rich.panel import Panel
from rich.prompt import Prompt
from rich.syntax import Syntax
from rich.table import Table
from rich.text import Text

from pr_reviewer.schemas.findings import Finding, FindingDraft, ReviewSummary, Severity
from pr_reviewer.schemas.review import ReviewAdvanceCommand

# Color map for severity badges
SEVERITY_STYLES: dict[str, str] = {
    Severity.CRITICAL.value: "bold red",
    Severity.HIGH.value: "red",
    Severity.MEDIUM.value: "yellow",
    Severity.LOW.value: "blue",
    Severity.INFO.value: "cyan",
}

SEVERITY_BADGES: dict[str, str] = {
    Severity.CRITICAL.value: "[bold red]CRITICAL[/bold red]",
    Severity.HIGH.value: "[red]HIGH[/red]",
    Severity.MEDIUM.value: "[yellow]MEDIUM[/yellow]",
    Severity.LOW.value: "[blue]LOW[/blue]",
    Severity.INFO.value: "[cyan]INFO[/cyan]",
}


def format_severity_badge(severity: Severity | str) -> str:
    """Return a standardized color-coded severity badge."""
    val = severity.value if isinstance(severity, Severity) else str(severity).lower()
    return SEVERITY_BADGES.get(val, f"[white]{val.upper()}[/white]")


def render_summary_panel(summary: ReviewSummary | dict[str, Any]) -> Panel:
    """Render executive summary, score, and recommendations inside a Rich Panel."""
    if isinstance(summary, dict):
        score = summary.get("score", 100)
        overall_risk = str(summary.get("overall_risk", "low")).upper()
        exec_summary = summary.get("executive_summary", "")
        recommendations = summary.get("key_recommendations", [])
        breakdown = summary.get("category_breakdown", {})
    else:
        score = summary.score
        overall_risk = summary.overall_risk.upper()
        exec_summary = summary.executive_summary
        recommendations = summary.key_recommendations
        breakdown = summary.category_breakdown

    risk_style = (
        "bold red" if overall_risk in ("CRITICAL", "HIGH") else "yellow" if overall_risk == "MEDIUM" else "green"
    )

    header = (
        f"[bold]Health Score:[/bold] {score}/100  |  "
        f"[bold]Overall Risk:[/bold] [{risk_style}]{overall_risk}[/{risk_style}]"
    )

    elements: list[Any] = [Text.from_markup(header)]

    if breakdown:
        breakdown_str = "  |  ".join(f"{k.capitalize()}: {v}" for k, v in breakdown.items())
        elements.append(Text.from_markup(f"[dim]{breakdown_str}[/dim]"))

    elements.append(Text(""))
    elements.append(Text.from_markup("[bold]Executive Summary:[/bold]"))
    elements.append(Markdown(exec_summary) if exec_summary else Text("None"))

    if recommendations:
        elements.append(Text(""))
        elements.append(Text.from_markup("[bold]Key Recommendations:[/bold]"))
        for rec in recommendations:
            elements.append(Text.from_markup(f"  • {rec}"))

    return Panel(
        Group(*elements),
        title="[bold blue]PR Review Summary[/bold blue]",
        border_style="blue",
        box=box.ROUNDED,
    )


def render_findings_table(
    findings: Sequence[Finding | FindingDraft | dict[str, Any]],
) -> Table:
    """Render structured findings table with Category, Severity, File:Line, and Title."""
    table = Table(
        title="Review Findings",
        box=box.ROUNDED,
        header_style="bold magenta",
        show_lines=True,
    )
    table.add_column("#", style="dim", width=4, justify="right")
    table.add_column("Category", style="cyan", width=16)
    table.add_column("Severity", width=12, justify="center")
    table.add_column("Location", style="green", width=28)
    table.add_column("Finding Title", style="white")

    if not findings:
        table.add_row("-", "Clean", "[green]PASS[/green]", "-", "No issues discovered")
        return table

    for idx, item in enumerate(findings, start=1):
        if isinstance(item, (Finding, FindingDraft)):
            cat = item.category.value if hasattr(item.category, "value") else str(item.category)
            sev = item.severity.value if hasattr(item.severity, "value") else str(item.severity)
            loc = (
                f"{item.file_path}:{item.line_start}-{item.line_end}"
                if item.line_start > 0
                else f"{item.file_path}:(file)"
            )
            title = item.title
        else:
            cat = str(item.get("category", ""))
            sev = str(item.get("severity", ""))
            line_start = item.get("line_start", 0)
            line_end = item.get("line_end", 0)
            file_path = item.get("file_path", "")
            loc = f"{file_path}:{line_start}-{line_end}" if line_start > 0 else f"{file_path}:(file)"
            title = str(item.get("title", ""))

        badge = format_severity_badge(sev)
        table.add_row(str(idx), cat.capitalize(), badge, loc, title)

    return table


def render_diff_snippets(
    findings: Sequence[Finding | FindingDraft | dict[str, Any]],
    console: Console | None = None,
) -> None:
    """Render highlighted code snippets with scrubbed secret callout banners."""
    c = console or Console()

    for idx, item in enumerate(findings, start=1):
        if isinstance(item, (Finding, FindingDraft)):
            snippet = item.code_snippet
            desc = item.description
            title = item.title
            suggestion = item.suggestion
            file_path = item.file_path
            line_start = item.line_start
            line_end = item.line_end
        else:
            snippet = item.get("code_snippet")
            desc = item.get("description", "")
            title = item.get("title", "")
            suggestion = item.get("suggestion")
            file_path = item.get("file_path", "")
            line_start = item.get("line_start", 0)
            line_end = item.get("line_end", 0)

        # Look for scrubbed secrets indicator in snippet, description, or title
        has_redacted_secret = (
            "[REDACTED_SECRET]" in (snippet or "") or "[REDACTED_SECRET]" in desc or "secret" in title.lower()
        )

        elements: list[Any] = []

        if has_redacted_secret:
            elements.append(
                "[bold yellow]⚠ Scrubbed Secret Detected: Hardcoded credential scrubbed prior to analysis[/bold yellow]"
            )

        elements.append(f"[bold]Description:[/bold] {desc}")

        if snippet:
            lexer = "python"
            if file_path.endswith((".ts", ".tsx", ".js", ".jsx")):
                lexer = "typescript"
            elif file_path.endswith(".sql"):
                lexer = "sql"
            elif file_path.endswith((".yaml", ".yml")):
                lexer = "yaml"

            elements.append("\n[bold]Code Snippet:[/bold]")
            elements.append(Syntax(snippet, lexer, line_numbers=True, start_line=max(1, line_start)))

        if suggestion:
            elements.append(f"\n[bold green]Suggestion:[/bold green]\n{suggestion}")

        loc_label = f"{file_path}:{line_start}-{line_end}" if line_start > 0 else file_path
        panel_title = f"[bold]Finding #{idx}: {title} ({loc_label})[/bold]"

        c.print(
            Panel(
                Group(*elements),
                title=panel_title,
                border_style="yellow" if has_redacted_secret else "dim",
                box=box.ROUNDED,
            )
        )


def prompt_human_approval(
    summary: ReviewSummary | dict[str, Any],
    findings: Sequence[Finding | FindingDraft | dict[str, Any]],
    console: Console | None = None,
) -> ReviewAdvanceCommand:
    """Interactive human-in-the-loop approval prompt with Approve, Reject, or Modify choices."""
    c = console or Console()

    c.print("\n")
    c.print(
        Panel(
            "[bold white]Awaiting Human Review Approval Barrier[/bold white]\n"
            "Review findings and recommendations before permitting external actions.",
            title="[bold yellow]Human Gate Interrupt[/bold yellow]",
            border_style="yellow",
            box=box.ROUNDED,
        )
    )

    action_input = (
        Prompt.ask(
            "[bold cyan]Action[/bold cyan] ([bold green]a[/bold green]pprove / [bold red]r[/bold red]eject / [bold yellow]m[/bold yellow]odify)",
            choices=["a", "r", "m", "approve", "reject", "modify"],
            default="a",
            console=c,
        )
        .strip()
        .lower()
    )

    if action_input in ("a", "approve"):
        actions_str = Prompt.ask(
            "[bold cyan]Approved external actions[/bold cyan] (comma-separated)",
            default="export_markdown",
            console=c,
        )
        approved_actions = [act.strip() for act in actions_str.split(",") if act.strip()]
        return ReviewAdvanceCommand(action="approve", approved_actions=approved_actions)

    elif action_input in ("r", "reject"):
        feedback = Prompt.ask(
            "[bold red]Rejection feedback / reason[/bold red]",
            default="Review rejected",
        )
        return ReviewAdvanceCommand(action="reject", feedback=feedback, approved_actions=[])

    else:
        feedback = Prompt.ask(
            "[bold yellow]Modification instructions / notes[/bold yellow]",
            default="Modifications requested",
        )
        return ReviewAdvanceCommand(
            action="modify",
            feedback=feedback,
            approved_actions=["export_markdown"],
        )


def format_markdown_report(
    summary: ReviewSummary | dict[str, Any],
    findings: Sequence[Finding | FindingDraft | dict[str, Any]],
    title: str = "AI Pull Request Review Report",
) -> str:
    """Format full review report into a structured Markdown document."""
    if isinstance(summary, dict):
        score = summary.get("score", 100)
        overall_risk = str(summary.get("overall_risk", "low")).upper()
        exec_summary = summary.get("executive_summary", "")
        recommendations = summary.get("key_recommendations", [])
    else:
        score = summary.score
        overall_risk = summary.overall_risk.upper()
        exec_summary = summary.executive_summary
        recommendations = summary.key_recommendations

    lines: list[str] = [
        f"# {title}",
        "",
        f"- **Health Score:** {score}/100",
        f"- **Overall Risk:** {overall_risk}",
        f"- **Total Findings:** {len(findings)}",
        "",
        "## Executive Summary",
        "",
        exec_summary,
        "",
    ]

    if recommendations:
        lines.append("## Key Recommendations")
        lines.append("")
        for rec in recommendations:
            lines.append(f"- {rec}")
        lines.append("")

    lines.append("## Findings Details")
    lines.append("")

    if not findings:
        lines.append("No findings discovered. All review quality checks passed.")
        lines.append("")
        return "\n".join(lines)

    for idx, item in enumerate(findings, start=1):
        if isinstance(item, (Finding, FindingDraft)):
            cat = item.category.value if hasattr(item.category, "value") else str(item.category)
            sev = item.severity.value if hasattr(item.severity, "value") else str(item.severity)
            f_title = item.title
            desc = item.description
            sugg = item.suggestion
            file_path = item.file_path
            line_start = item.line_start
            line_end = item.line_end
            snippet = item.code_snippet
        else:
            cat = str(item.get("category", ""))
            sev = str(item.get("severity", ""))
            f_title = str(item.get("title", ""))
            desc = str(item.get("description", ""))
            sugg = item.get("suggestion")
            file_path = item.get("file_path", "")
            line_start = item.get("line_start", 0)
            line_end = item.get("line_end", 0)
            snippet = item.get("code_snippet")

        loc = f"`{file_path}:{line_start}-{line_end}`" if line_start > 0 else f"`{file_path}`"

        lines.append(f"### {idx}. {f_title}")
        lines.append(f"- **Severity:** {sev.upper()}")
        lines.append(f"- **Category:** {cat.capitalize()}")
        lines.append(f"- **Location:** {loc}")
        lines.append("")
        lines.append(desc)
        lines.append("")

        if snippet:
            lines.append("```")
            lines.append(snippet)
            lines.append("```")
            lines.append("")

        if sugg:
            lines.append(f"**Suggestion:** {sugg}")
            lines.append("")

    return "\n".join(lines)
