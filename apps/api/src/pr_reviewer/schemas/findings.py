"""Domain findings and report summary schemas."""

import hashlib
import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


class FindingCategory(StrEnum):
    """Quality review specialty category."""

    CORRECTNESS = "correctness"
    SECURITY = "security"
    MAINTAINABILITY = "maintainability"


class Severity(StrEnum):
    """Finding severity rating with numeric rank comparison support."""

    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"

    @property
    def rank(self) -> int:
        ranks = {
            Severity.CRITICAL: 5,
            Severity.HIGH: 4,
            Severity.MEDIUM: 3,
            Severity.LOW: 2,
            Severity.INFO: 1,
        }
        return ranks[self]

    def _get_rank(self, other: Any) -> int | None:
        if isinstance(other, Severity):
            return other.rank
        if isinstance(other, str):
            try:
                return Severity(other).rank
            except ValueError:
                return None
        return None

    def __lt__(self, other: Any) -> bool:
        other_rank = self._get_rank(other)
        if other_rank is None:
            return NotImplemented
        return self.rank < other_rank

    def __gt__(self, other: Any) -> bool:
        other_rank = self._get_rank(other)
        if other_rank is None:
            return NotImplemented
        return self.rank > other_rank

    def __le__(self, other: Any) -> bool:
        other_rank = self._get_rank(other)
        if other_rank is None:
            return NotImplemented
        return self.rank <= other_rank

    def __ge__(self, other: Any) -> bool:
        other_rank = self._get_rank(other)
        if other_rank is None:
            return NotImplemented
        return self.rank >= other_rank


def compute_fingerprint(
    category: FindingCategory | str,
    file_path: str,
    line_start: int,
    title: str,
) -> str:
    """Generate deterministic SHA-256 fingerprint for deduplication."""
    cat_str = category.value if isinstance(category, FindingCategory) else str(category)
    normalized_title = title.lower().strip()
    raw = f"{cat_str}:{file_path}:{line_start}:{normalized_title}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


class FindingDraft(BaseModel):
    """Specialist review finding draft prior to location validation and persistence."""

    category: FindingCategory
    severity: Severity
    file_path: str
    line_start: int = Field(
        ge=0, description="Starting line in the changed file (0 for file-level)"
    )
    line_end: int = Field(
        ge=0, description="Ending line in the changed file (0 for file-level)"
    )
    title: str = Field(description="Concise description of the finding")
    description: str = Field(description="Detailed explanation and risk analysis")
    suggestion: str | None = Field(
        default=None, description="Actionable remediation advice or code diff"
    )
    code_snippet: str | None = Field(
        default=None, description="Relevant code snippet from diff"
    )
    corroborated_by_tool: str | None = Field(
        default=None, description="Static analysis tool that corroborated finding"
    )
    confidence_score: float = Field(
        default=0.8,
        ge=0.0,
        le=1.0,
        description="Confidence rating, boosted to 1.0 upon static corroboration",
    )

    @model_validator(mode="after")
    def validate_line_bounds(self) -> "FindingDraft":
        if self.line_end < self.line_start:
            raise ValueError(
                f"line_end ({self.line_end}) cannot be less than line_start ({self.line_start})"
            )
        return self


FindingStatus = Literal["open", "accepted", "dismissed"]


class Finding(FindingDraft):
    """Persisted review finding with relational identity and deduplication metadata."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    review_id: str
    file_id: str | None = None
    corroborated_by_tool: str | None = None
    confidence_score: float = Field(default=0.8, ge=0.0, le=1.0)
    status: FindingStatus = "open"
    dedupe_fingerprint: str = ""
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @model_validator(mode="after")
    def ensure_fingerprint(self) -> "Finding":
        if not self.dedupe_fingerprint:
            self.dedupe_fingerprint = compute_fingerprint(
                category=self.category,
                file_path=self.file_path,
                line_start=self.line_start,
                title=self.title,
            )
        return self

    @classmethod
    def from_draft(
        cls,
        draft: FindingDraft,
        review_id: str,
        file_id: str | None = None,
        corroborated_by_tool: str | None = None,
        confidence_score: float | None = None,
        status: FindingStatus = "open",
        dedupe_fingerprint: str | None = None,
    ) -> "Finding":
        """Instantiate a persisted Finding from an LLM draft finding."""
        fingerprint = (
            dedupe_fingerprint
            if dedupe_fingerprint is not None
            else compute_fingerprint(
                category=draft.category,
                file_path=draft.file_path,
                line_start=draft.line_start,
                title=draft.title,
            )
        )
        resolved_tool = (
            corroborated_by_tool
            if corroborated_by_tool is not None
            else draft.corroborated_by_tool
        )
        resolved_confidence = (
            confidence_score if confidence_score is not None else draft.confidence_score
        )
        return cls(
            category=draft.category,
            severity=draft.severity,
            file_path=draft.file_path,
            line_start=draft.line_start,
            line_end=draft.line_end,
            title=draft.title,
            description=draft.description,
            suggestion=draft.suggestion,
            code_snippet=draft.code_snippet,
            review_id=review_id,
            file_id=file_id,
            corroborated_by_tool=resolved_tool,
            confidence_score=resolved_confidence,
            status=status,
            dedupe_fingerprint=fingerprint,
        )


OverallRisk = Literal["low", "medium", "high", "critical"]


class ReviewSummary(BaseModel):
    """Executive review summary synthesizing findings across all specialties."""

    overall_risk: OverallRisk = "low"
    score: int = Field(
        default=100,
        ge=0,
        le=100,
        description="Overall health score from 0 (poor) to 100 (clean)",
    )
    executive_summary: str = Field(
        description="High-level narrative summarizing PR changes and findings"
    )
    key_recommendations: list[str] = Field(
        default_factory=list, description="Top actionable recommendations"
    )
    category_breakdown: dict[str, int] = Field(
        default_factory=dict, description="Finding counts partitioned by category"
    )
