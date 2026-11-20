"""Mandatory failure-path tests for the AI Pull Request Reviewer.

Implements the three core failure-path test contracts required by the project specification:
1. test_failure_missing_input: Nonexistent diff file raises InvalidDiffError.
2. test_failure_invalid_model_output: Corrupted model output exhausts retries and raises LLMOutputError.
3. test_failure_timeout: Timeout triggers cancellation and raises LLMUnavailableError.
"""

from pathlib import Path

import httpx
import pytest

from pr_reviewer.diff.parser import read_diff_file
from pr_reviewer.diff.schemas import FileDiff, Hunk, ReviewContext
from pr_reviewer.errors import InvalidDiffError, LLMOutputError, LLMUnavailableError
from pr_reviewer.llm.fake import FakeReviewerModel
from pr_reviewer.llm.ollama import OllamaReviewerModel
from pr_reviewer.schemas.findings import FindingCategory


@pytest.fixture
def dummy_file_diff() -> FileDiff:
    """Minimal in-memory FileDiff fixture."""
    return FileDiff(
        filename="src/service.py",
        status="modified",
        additions=1,
        deletions=0,
        hunks=[
            Hunk(
                old_start=1,
                old_lines=1,
                new_start=1,
                new_lines=2,
                lines=[" def handle():", "+    pass"],
            )
        ],
        modified_lines=[2],
        modified_intervals=[(2, 2)],
    )


@pytest.fixture
def dummy_context() -> ReviewContext:
    """Minimal in-memory ReviewContext fixture."""
    return ReviewContext(pr_title="test: test failure paths")


# ---------------------------------------------------------------------------
# Mandated Failure Path 1: Missing Input
# ---------------------------------------------------------------------------


def test_failure_missing_input(tmp_path: Path) -> None:
    """Test that attempting to read or process a nonexistent diff file raises InvalidDiffError."""
    nonexistent_path = tmp_path / "does_not_exist_anywhere.diff"

    assert not nonexistent_path.exists()

    with pytest.raises(InvalidDiffError) as exc_info:
        read_diff_file(nonexistent_path)

    assert exc_info.value.status_code == 422
    assert exc_info.value.code == "invalid_diff"
    assert "not found" in exc_info.value.detail.lower()


# ---------------------------------------------------------------------------
# Mandated Failure Path 2: Invalid Model Output
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_failure_invalid_model_output(
    dummy_file_diff: FileDiff,
    dummy_context: ReviewContext,
) -> None:
    """Test that corrupted or unparseable model output exhausts all retries and raises LLMOutputError."""
    # 1. Test with OllamaReviewerModel exhausting retries on unparseable garbage output
    call_attempts = 0

    def unparseable_handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_attempts
        call_attempts += 1
        # Always return corrupted JSON that violates schema
        return httpx.Response(
            200,
            json={
                "message": {
                    "role": "assistant",
                    "content": "INTERNAL SERVER ERROR / MALFORMED OUTPUT {[[}}",
                }
            },
        )

    transport = httpx.MockTransport(unparseable_handler)
    max_retries = 2

    async with OllamaReviewerModel(
        max_retries=max_retries, transport=transport
    ) as ollama_model:
        with pytest.raises(LLMOutputError) as exc_info:
            await ollama_model.review_specialist(
                category=FindingCategory.CORRECTNESS,
                file_diff=dummy_file_diff,
                context=dummy_context,
            )

        assert exc_info.value.status_code == 502
        assert exc_info.value.code == "llm_output_error"
        assert call_attempts == max_retries + 1

    # 2. Test with FakeReviewerModel should_fail_output flag
    fake_model = FakeReviewerModel(should_fail_output=True)
    with pytest.raises(LLMOutputError) as fake_exc_info:
        await fake_model.review_specialist(
            category=FindingCategory.CORRECTNESS,
            file_diff=dummy_file_diff,
            context=dummy_context,
        )

    assert fake_exc_info.value.status_code == 502
    assert fake_exc_info.value.code == "llm_output_error"


# ---------------------------------------------------------------------------
# Mandated Failure Path 3: Timeout
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_failure_timeout(
    dummy_file_diff: FileDiff,
    dummy_context: ReviewContext,
) -> None:
    """Test that LLM request timeout triggers cancellation and raises LLMUnavailableError."""

    # 1. Test with OllamaReviewerModel timeout simulation via MockTransport
    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout(
            "The read operation timed out",
            request=request,
        )

    transport = httpx.MockTransport(timeout_handler)

    async with OllamaReviewerModel(
        timeout_seconds=0.1, transport=transport
    ) as ollama_model:
        with pytest.raises(LLMUnavailableError) as exc_info:
            await ollama_model.review_specialist(
                category=FindingCategory.SECURITY,
                file_diff=dummy_file_diff,
                context=dummy_context,
            )

        assert exc_info.value.status_code == 503
        assert exc_info.value.code == "llm_unavailable"
        assert "timed out" in exc_info.value.detail.lower()

    # 2. Test with FakeReviewerModel should_timeout flag
    fake_model = FakeReviewerModel(should_timeout=True)
    with pytest.raises(LLMUnavailableError) as fake_exc_info:
        await fake_model.review_specialist(
            category=FindingCategory.SECURITY,
            file_diff=dummy_file_diff,
            context=dummy_context,
        )

    assert fake_exc_info.value.status_code == 503
    assert fake_exc_info.value.code == "llm_unavailable"


# ---------------------------------------------------------------------------
# Supplementary Failure Path: Connection Error
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_failure_connection_refused(
    dummy_file_diff: FileDiff,
    dummy_context: ReviewContext,
) -> None:
    """Test that connection failure to Ollama raises LLMUnavailableError."""

    def connection_error_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(
            "Connection refused by target machine", request=request
        )

    transport = httpx.MockTransport(connection_error_handler)

    async with OllamaReviewerModel(transport=transport) as ollama_model:
        with pytest.raises(LLMUnavailableError) as exc_info:
            await ollama_model.review_specialist(
                category=FindingCategory.MAINTAINABILITY,
                file_diff=dummy_file_diff,
                context=dummy_context,
            )

        assert exc_info.value.status_code == 503
        assert exc_info.value.code == "llm_unavailable"
        assert "unavailable" in exc_info.value.detail.lower()


# ---------------------------------------------------------------------------
# Mandated Failure Path 4: Tool Failure (Static Analysis Missing or Crashing)
# ---------------------------------------------------------------------------


def test_failure_tool_failure(
    dummy_file_diff: FileDiff, caplog: pytest.LogCaptureFixture
) -> None:
    """Test that missing or crashing linters gracefully degrade with zero unhandled exceptions."""
    import logging
    from unittest.mock import patch

    from pr_reviewer.static_analysis.runner import StaticAnalysisRunner

    # 1. Test missing linters on host
    runner_missing = StaticAnalysisRunner(
        ruff_path="/nonexistent/bin/ruff",
        bandit_path="/nonexistent/bin/bandit",
    )
    with caplog.at_level(logging.WARNING):
        alerts = runner_missing.analyze(file_diffs=[dummy_file_diff])

    assert alerts == []
    assert any("not found on path" in rec.message.lower() for rec in caplog.records)

    # 2. Test crashing / non-zero error linters (exit code > 1)
    caplog.clear()
    runner = StaticAnalysisRunner()

    with patch("subprocess.run") as mock_run:
        mock_run.return_value.returncode = 2
        mock_run.return_value.stderr = "Internal crash: segmentation fault"
        mock_run.return_value.stdout = ""

        with caplog.at_level(logging.WARNING):
            alerts_crash = runner.run_ruff(target_dir=Path("/tmp"), files=["dummy.py"])
            bandit_crash = runner.run_bandit(
                target_dir=Path("/tmp"), files=["dummy.py"]
            )

        assert alerts_crash == []
        assert bandit_crash == []
        assert any(
            "unexpected error code" in rec.message.lower() for rec in caplog.records
        )

    # 3. Test unexpected subprocess exception (e.g. PermissionError)
    caplog.clear()
    with patch("subprocess.run", side_effect=PermissionError("Permission denied")):
        with caplog.at_level(logging.WARNING):
            alerts_exc = runner.run_ruff(target_dir=Path("/tmp"), files=["dummy.py"])
        assert alerts_exc == []
        assert any("failed to execute" in rec.message.lower() for rec in caplog.records)
