"""Domain schemas for coding guidelines and chunk management."""

import uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

from pr_reviewer.schemas.findings import FindingCategory, Severity


class GuidelineChunk(BaseModel):
    """Parsed markdown guideline chunk with semantic tags."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    guideline_id: str
    title: str
    category: FindingCategory = FindingCategory.MAINTAINABILITY
    severity: Severity = Severity.MEDIUM
    content: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class GuidelineCreate(BaseModel):
    """Payload to ingest a new guideline document."""

    title: str = Field(description="Document or standard title")
    category: FindingCategory = Field(
        default=FindingCategory.MAINTAINABILITY,
        description="Default category for guidelines in this document",
    )
    content: str = Field(description="Markdown guideline content")


class GuidelineView(BaseModel):
    """Relational view of an ingested coding guideline document."""

    id: str
    title: str
    category: FindingCategory
    content: str
    chunk_count: int = Field(default=1, ge=1)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
