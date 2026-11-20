"""Review schemas and commands for review session management and human approval gate."""

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from pr_reviewer.schemas.findings import Finding, ReviewSummary

ReviewStatus = Literal[
    "pending", "analyzing", "awaiting_approval", "completed", "failed"
]
ApprovalStatus = Literal["pending", "approved", "rejected", "modified"]
SourceType = Literal["local_diff", "git_range", "github_pr"]


class ReviewAdvanceCommand(BaseModel):
    """Command schema for resuming review execution from the human approval gate."""

    action: Literal["approve", "reject", "modify"] = "approve"
    approved_actions: list[str] = Field(
        default_factory=lambda: ["export_markdown"],
        description="List of external actions permitted to execute (e.g. 'export_markdown', 'post_github')",
    )
    feedback: str | None = Field(
        default=None,
        description="Optional human feedback or modification instructions",
    )
    modified_summary: dict[str, Any] | None = Field(
        default=None,
        description="Optional modified review summary dictionary if action is 'modify'",
    )


class ReviewCreate(BaseModel):
    """Payload to initiate a new review session."""

    repository_id: str | None = None
    title: str = "Code Review"
    source_type: SourceType = "local_diff"
    raw_diff: str
    repo_path_or_url: str | None = None
    guidelines: list[str] = Field(default_factory=list)


class ReviewView(BaseModel):
    """Full view of a review session."""

    id: str
    repository_id: str | None = None
    title: str
    source_type: SourceType
    status: ReviewStatus
    raw_diff_hash: str
    summary_markdown: str | None = None
    risk_score: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    findings: list[Finding] = Field(default_factory=list)
    summary: ReviewSummary | None = None
