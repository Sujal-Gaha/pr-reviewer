"""Automated tests for CLI application and scripted demo runner."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from rich.console import Console
from typer.testing import CliRunner

from pr_reviewer import __version__
from pr_reviewer.cli.formatter import prompt_human_approval, render_diff_snippets
from pr_reviewer.cli.main import app
from pr_reviewer.demo import run_demo
from pr_reviewer.schemas.findings import FindingCategory, FindingDraft, Severity

runner = CliRunner()
SAMPLE_DATA_DIR = Path(__file__).resolve().parent.parent / "sample_data"


def test_cli_version() -> None:
    """Asserts version output and 0 exit code."""
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert f"pr-reviewer v{__version__}" in result.stdout


def test_cli_check_health(tmp_path: Path) -> None:
    """Asserts health reporting with SQLite and Ollama checks."""
    chk_file = tmp_path / "check.db"
    db_file = tmp_path / "db.db"

    with patch.dict(
        "os.environ",
        {
            "REVIEWER_CHECKPOINT_PATH": str(chk_file),
            "REVIEWER_DATABASE_PATH": str(db_file),
            "REVIEWER_OLLAMA_BASE_URL": "http://127.0.0.1:9",  # unreachable mock
        },
    ):
        result = runner.invoke(app, ["check-health"])
        assert result.exit_code == 0
        assert "AI Pull Request Reviewer — Health Status" in result.stdout
        assert "SQLite Checkpointer" in result.stdout
        assert "Relational Database" in result.stdout
        assert "Ollama Service" in result.stdout


def test_cli_check_health_mock_ollama_success(tmp_path: Path) -> None:
    """Asserts health reporting when Ollama service is reachable and model is available."""
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"models": [{"name": "qwen2.5-coder:7b"}, {"name": "nomic-embed-text:latest"}]}

    with (
        patch("httpx.get", return_value=mock_resp),
        patch.dict("os.environ", {"REVIEWER_OLLAMA_MODEL": "qwen2.5-coder:7b"}),
    ):
        result = runner.invoke(app, ["check-health"])
        assert result.exit_code == 0
        assert "OK" in result.stdout
        assert "qwen2.5-coder:7b" in result.stdout


def test_cli_review_stdin(tmp_path: Path) -> None:
    """Tests diff supplied via stdin producing structured output and pausing at human gate."""
    chk_file = tmp_path / "stdin_chk.db"
    sample_diff = (SAMPLE_DATA_DIR / "sample_feature.diff").read_text(encoding="utf-8")

    result = runner.invoke(
        app,
        ["review", "-", "--fake", "--checkpoint-path", str(chk_file)],
        input=sample_diff,
    )
    assert result.exit_code == 0
    assert "Starting PR Review session" in result.stdout
    assert "Review Findings" in result.stdout
    assert "Review execution paused at Human Approval Gate" in result.stdout
    assert "pr-reviewer resume" in result.stdout


def test_cli_review_file(tmp_path: Path) -> None:
    """Tests diff file path input with FakeReviewerModel."""
    diff_file = SAMPLE_DATA_DIR / "sample_feature.diff"
    chk_file = tmp_path / "file_chk.db"

    result = runner.invoke(
        app,
        [
            "review",
            str(diff_file),
            "--model",
            "fake",
            "--checkpoint-path",
            str(chk_file),
        ],
    )
    assert result.exit_code == 0
    assert "Starting PR Review session" in result.stdout
    assert "PR Review Summary" in result.stdout
    assert "Review execution paused at Human Approval Gate" in result.stdout


def test_cli_review_auto_approve(tmp_path: Path) -> None:
    """Tests --auto-approve flag resumes gate and completes execution in one pass."""
    diff_file = SAMPLE_DATA_DIR / "sample_feature.diff"
    chk_file = tmp_path / "auto_chk.db"

    result = runner.invoke(
        app,
        [
            "review",
            str(diff_file),
            "--fake",
            "--auto-approve",
            "--checkpoint-path",
            str(chk_file),
        ],
    )
    assert result.exit_code == 0
    assert "Auto-approving human review gate" in result.stdout
    assert "export_markdown: completed" in result.stdout


def test_cli_review_markdown_and_json_output(tmp_path: Path) -> None:
    """Tests exporting report to markdown and json files."""
    diff_file = SAMPLE_DATA_DIR / "sample_feature.diff"
    md_out = tmp_path / "report.md"
    json_out = tmp_path / "report.json"

    # 1. Markdown export
    res_md = runner.invoke(
        app,
        [
            "review",
            str(diff_file),
            "--fake",
            "--auto-approve",
            "--output",
            "markdown",
            "-o",
            str(md_out),
            "--checkpoint-path",
            str(tmp_path / "md_chk.db"),
        ],
    )
    assert res_md.exit_code == 0
    assert md_out.exists()
    assert "# AI Pull Request Review Report" in md_out.read_text(encoding="utf-8")

    # 2. JSON export
    res_json = runner.invoke(
        app,
        [
            "review",
            str(diff_file),
            "--fake",
            "--auto-approve",
            "--output",
            "json",
            "-o",
            str(json_out),
            "--checkpoint-path",
            str(tmp_path / "json_chk.db"),
        ],
    )
    assert res_json.exit_code == 0
    assert json_out.exists()
    payload = json.loads(json_out.read_text(encoding="utf-8"))
    assert "review_summary" in payload


def test_cli_resume_interrupted_review(tmp_path: Path) -> None:
    """Tests checkpoint persistence and resumption via CLI command."""
    diff_file = SAMPLE_DATA_DIR / "sample_feature.diff"
    chk_file = tmp_path / "resume_chk.db"
    fixed_thread = "test-resume-thread-101"

    # Step 1: Run review and verify it pauses at human gate
    run_res = runner.invoke(
        app,
        [
            "review",
            str(diff_file),
            "--fake",
            "--thread-id",
            fixed_thread,
            "--checkpoint-path",
            str(chk_file),
        ],
    )
    assert run_res.exit_code == 0
    assert "Review execution paused at Human Approval Gate" in run_res.stdout
    assert fixed_thread in run_res.stdout

    # Step 2: Resume with 'approve' action
    resume_res = runner.invoke(
        app,
        [
            "resume",
            fixed_thread,
            "--action",
            "approve",
            "--approved-action",
            "export_markdown",
            "--checkpoint-path",
            str(chk_file),
        ],
    )
    assert resume_res.exit_code == 0
    assert f"Session {fixed_thread} resumed with action 'approve'" in resume_res.stdout
    assert "export_markdown: completed" in resume_res.stdout


def test_cli_resume_nonexistent_thread(tmp_path: Path) -> None:
    """Tests resuming an unknown thread ID fails cleanly with informative error."""
    chk_file = tmp_path / "empty_chk.db"
    # Create empty db file
    chk_file.touch()

    res = runner.invoke(
        app,
        [
            "resume",
            "nonexistent-thread-id",
            "--checkpoint-path",
            str(chk_file),
        ],
    )
    assert res.exit_code == 1
    assert "No session found for thread ID" in res.stdout


def test_cli_review_git_target(tmp_path: Path) -> None:
    """Tests running review on git revision target (e.g. HEAD)."""
    chk_file = tmp_path / "git_chk.db"
    res = runner.invoke(
        app,
        [
            "review",
            "HEAD",
            "--fake",
            "--auto-approve",
            "--checkpoint-path",
            str(chk_file),
        ],
    )
    assert res.exit_code == 0
    assert "Starting PR Review session" in res.stdout


@pytest.mark.asyncio
async def test_demo_fake_execution(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verifies end-to-end execution of demo.py with zero dependencies."""
    # Direct test of run_demo with fake model and non-interactive simulation
    demo_chk = tmp_path / "test_demo_chk.db"
    demo_rpt = tmp_path / "test_demo_rpt.md"

    monkeypatch.setattr("pr_reviewer.demo.DEMO_CHECKPOINT_PATH", demo_chk)
    monkeypatch.setattr("pr_reviewer.demo.DEMO_REPORT_PATH", demo_rpt)

    await run_demo(use_fake=True, interactive=False)

    assert demo_chk.exists(), "Expected checkpoint database to be persisted on disk"
    assert demo_rpt.exists(), "Expected Markdown report to be exported"
    report_text = demo_rpt.read_text(encoding="utf-8")
    assert "# AI Pull Request Review — Scripted Demo Report" in report_text
    assert "Health Score:" in report_text
    assert "Hardcoded Secret Detected" in report_text or "[REDACTED_SECRET]" in report_text


def test_render_diff_snippets_displays_content_and_secret_banner() -> None:
    """Tests that render_diff_snippets displays description, snippet, syntax, and secret warning."""
    finding = FindingDraft(
        category=FindingCategory.SECURITY,
        severity=Severity.CRITICAL,
        file_path="src/api/auth.py",
        line_start=15,
        line_end=16,
        title="Hardcoded API Secret Detected",
        description="Scrubbed secret token detected in production code.",
        suggestion="Extract API keys to environment variables or secret manager.",
        code_snippet='AWS_KEY = "[REDACTED_SECRET]"',
    )

    test_console = Console(record=True, width=120)
    render_diff_snippets([finding], console=test_console)
    output = test_console.export_text()

    assert "Finding #1: Hardcoded API Secret Detected (src/api/auth.py:15-16)" in output
    assert "⚠ Scrubbed Secret Detected: Hardcoded credential scrubbed prior to analysis" in output
    assert "Scrubbed secret token detected in production code." in output
    assert 'AWS_KEY = "[REDACTED_SECRET]"' in output
    assert "Suggestion:" in output
    assert "Extract API keys to environment variables or secret manager." in output


def test_render_diff_snippets_normal_finding() -> None:
    """Tests that normal finding diff snippet renders without secret warning."""
    finding = FindingDraft(
        category=FindingCategory.MAINTAINABILITY,
        severity=Severity.MEDIUM,
        file_path="src/utils/math.py",
        line_start=40,
        line_end=42,
        title="Excessive Cyclomatic Complexity",
        description="Function contains deeply nested conditionals.",
        suggestion="Refactor into smaller helper functions.",
        code_snippet="def complex_calc(x, y):\n    return x + y",
    )

    test_console = Console(record=True, width=120)
    render_diff_snippets([finding], console=test_console)
    output = test_console.export_text()

    assert "Finding #1: Excessive Cyclomatic Complexity (src/utils/math.py:40-42)" in output
    assert "Scrubbed Secret Detected" not in output
    assert "Function contains deeply nested conditionals." in output
    assert "def complex_calc" in output
    assert "Suggestion:" in output
    assert "Refactor into smaller helper functions." in output


def test_prompt_human_approval_options() -> None:
    """Tests prompt_human_approval handling of approve, reject, and modify choices."""
    summary = {"overall_risk": "low", "score": 100, "executive_summary": "Clean code"}
    findings: list[FindingDraft] = []

    # 1. Test approve
    with patch("rich.prompt.Prompt.ask", side_effect=["a", "export_markdown,post_github"]):
        cmd_approve = prompt_human_approval(summary, findings)
        assert cmd_approve.action == "approve"
        assert cmd_approve.approved_actions == ["export_markdown", "post_github"]

    # 2. Test reject
    with patch("rich.prompt.Prompt.ask", side_effect=["r", "Architecture redesign required"]):
        cmd_reject = prompt_human_approval(summary, findings)
        assert cmd_reject.action == "reject"
        assert cmd_reject.feedback == "Architecture redesign required"
        assert cmd_reject.approved_actions == []

    # 3. Test modify
    with patch("rich.prompt.Prompt.ask", side_effect=["m", "Please add test coverage"]):
        cmd_modify = prompt_human_approval(summary, findings)
        assert cmd_modify.action == "modify"
        assert cmd_modify.feedback == "Please add test coverage"
        assert "export_markdown" in cmd_modify.approved_actions
