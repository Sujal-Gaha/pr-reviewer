"""Opt-in live model smoke test for Ollama execution.

Skipped by default in standard test suites and CI; runs only when
explicitly enabled via REVIEWER_RUN_OLLAMA_TESTS=1.
"""

import os

import pytest

from pr_reviewer.diff.schemas import FileDiff, ReviewContext
from pr_reviewer.llm.ollama import OllamaReviewerModel
from pr_reviewer.schemas.findings import FindingCategory


@pytest.mark.ollama
async def test_live_ollama_specialist_review() -> None:
    """Test specialist review against live Ollama model with structured output."""
    if os.environ.get("REVIEWER_RUN_OLLAMA_TESTS") != "1":
        pytest.skip("Skipped: REVIEWER_RUN_OLLAMA_TESTS!=1. Set to 1 to run live Ollama tests.")

    model = OllamaReviewerModel()
    file_diff = FileDiff(
        filename="src/utils.py",
        status="modified",
        additions=3,
        deletions=0,
        modified_intervals=[(10, 12)],
        is_binary=False,
    )
    context = ReviewContext(repo_path_or_url="local", guidelines=[])

    findings = await model.review_specialist(FindingCategory.CORRECTNESS, file_diff, context)
    assert isinstance(findings, list)
