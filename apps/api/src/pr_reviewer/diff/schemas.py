"""Data schemas for diff parsing, hunk representation, and ingestion."""

from typing import Any, Literal

from pydantic import BaseModel, Field

FileStatus = Literal["added", "modified", "deleted", "renamed", "binary"]


class Hunk(BaseModel):
    """Represents a unified diff hunk."""

    old_start: int
    old_lines: int
    new_start: int
    new_lines: int
    lines: list[str] = Field(default_factory=list)
    enclosing_context: str | None = None


class FileDiff(BaseModel):
    """Represents changes in a single file parsed from a unified diff."""

    filename: str
    old_path: str | None = None
    new_path: str | None = None
    status: FileStatus = "modified"
    is_binary: bool = False
    additions: int = 0
    deletions: int = 0
    hunks: list[Hunk] = Field(default_factory=list)
    modified_lines: list[int] = Field(default_factory=list)
    modified_intervals: list[tuple[int, int]] = Field(default_factory=list)

    def is_line_modified(self, line_num: int) -> bool:
        """Check if a line number falls within any modified line in this file."""
        if line_num in self.modified_lines:
            return True
        return any(start <= line_num <= end for start, end in self.modified_intervals)


class DiffSummary(BaseModel):
    """Aggregated summary of changes across all files in a diff."""

    total_files: int = 0
    total_additions: int = 0
    total_deletions: int = 0
    has_binaries: bool = False
    has_secrets_redacted: bool = False
    file_summaries: list[dict[str, Any]] = Field(default_factory=list)


class DiffIngestResult(BaseModel):
    """Result of diff ingestion, parsing, and filtering."""

    diff_summary: DiffSummary
    files: list[FileDiff] = Field(default_factory=list)
    is_empty: bool = False
    is_binary_only: bool = False


class ReviewContext(BaseModel):
    """Contextual metadata passed to review specialists and synthesis."""

    repo_path_or_url: str = ""
    guidelines: list[str] = Field(default_factory=list)
    pr_title: str | None = None
    pr_description: str | None = None
    extra: dict[str, Any] = Field(default_factory=dict)
