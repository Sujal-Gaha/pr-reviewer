from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

app = typer.Typer(
    name="pr-reviewer",
    help="AI Pull Request Reviewer: Parallel specialist review engine for git diffs.",
    no_args_is_help=True,
)
console = Console()


@app.command()
def review(
    target: Annotated[
        str,
        typer.Argument(help="Path to a diff file, Git revision range (HEAD~1), or GitHub PR URL"),
    ],
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="Write review report Markdown to file"),
    ] = None,
    fake: Annotated[
        bool,
        typer.Option("--fake", help="Use deterministic FakeReviewerModel without Ollama"),
    ] = False,
) -> None:
    """Analyze a diff and produce a structured review report."""
    console.print(f"[bold green]Starting review for target:[/bold green] {target} (fake={fake})")
    console.print("[yellow]Core review pipeline will execute in Phase 3/4.[/yellow]")


@app.command()
def version() -> None:
    """Print version and exit."""
    from pr_reviewer import __version__

    console.print(f"pr-reviewer v{__version__}")


def main() -> None:
    app()


if __name__ == "__main__":
    main()
