"""Server-Sent Events (SSE) schemas for streaming review workflow execution."""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

from pr_reviewer.schemas.findings import Finding, FindingDraft, ReviewSummary


class ReviewEventType(StrEnum):
    """Categorized event types emitted during review graph streaming."""

    NODE_START = "node_start"
    FINDING_DISCOVERED = "finding_discovered"
    AWAITING_APPROVAL = "awaiting_approval"
    COMPLETED = "completed"
    ERROR = "error"


class BaseReviewEvent(BaseModel):
    """Base event payload containing review identity and UTC timestamp."""

    review_id: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class NodeStartEvent(BaseReviewEvent):
    """Emitted when a graph node starts executing."""

    event: Literal["node_start"] = "node_start"
    node: str


class FindingDiscoveredEvent(BaseReviewEvent):
    """Emitted when a new finding draft is validated and produced."""

    event: Literal["finding_discovered"] = "finding_discovered"
    finding: Finding | FindingDraft


class AwaitingApprovalEvent(BaseReviewEvent):
    """Emitted when review execution pauses at the human approval gate."""

    event: Literal["awaiting_approval"] = "awaiting_approval"
    summary: ReviewSummary | dict[str, Any]


class CompletedEvent(BaseReviewEvent):
    """Emitted when review execution finishes all post-approval tasks."""

    event: Literal["completed"] = "completed"
    summary: ReviewSummary | dict[str, Any]
    findings_count: int = 0


class ErrorEvent(BaseReviewEvent):
    """Emitted when review execution fails."""

    event: Literal["error"] = "error"
    detail: str
    code: str = "review_error"


ReviewStreamEvent = Annotated[
    NodeStartEvent
    | FindingDiscoveredEvent
    | AwaitingApprovalEvent
    | CompletedEvent
    | ErrorEvent,
    Field(discriminator="event"),
]


def format_sse(event: ReviewStreamEvent) -> str:
    """Format event model into a compliant SSE wire protocol string."""
    return f"event: {event.event}\ndata: {event.model_dump_json()}\n\n"
