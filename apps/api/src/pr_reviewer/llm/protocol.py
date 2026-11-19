"""Typed Protocol definition for LLM reviewers."""

from typing import Protocol, runtime_checkable

from pr_reviewer.diff.schemas import FileDiff, ReviewContext
from pr_reviewer.schemas.findings import FindingCategory, FindingDraft, ReviewSummary


@runtime_checkable
class ReviewerModel(Protocol):
    """Protocol defining all LLM capabilities. Implemented by OllamaReviewerModel and FakeReviewerModel."""

    async def review_specialist(
        self,
        category: FindingCategory,
        file_diff: FileDiff,
        context: ReviewContext,
    ) -> list[FindingDraft]:
        """Perform targeted review on a single changed file for a specific specialty."""
        ...

    async def synthesize_report(
        self,
        review_context: ReviewContext,
        findings: list[FindingDraft],
    ) -> ReviewSummary:
        """Synthesize overall executive summary, score, and key recommendations."""
        ...
