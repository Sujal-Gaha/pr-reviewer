"""Diff parsing, secret scrubbing, and filtering engine."""

from pr_reviewer.diff.filters import (
    BINARY_EXTENSIONS,
    LOCKFILE_NAMES,
    MINIFIED_SUFFIXES,
    is_binary_path,
    is_lockfile_or_minified,
    should_ignore_file,
    validate_diff_size,
)
from pr_reviewer.diff.parser import (
    UnifiedDiffParser,
    extract_enclosing_context,
    parse_diff,
    parse_diff_file,
    read_diff_file,
)
from pr_reviewer.diff.redactor import (
    REDACTION_MARKER,
    redact_diff_lines,
    redact_secrets,
)
from pr_reviewer.diff.schemas import (
    DiffIngestResult,
    DiffSummary,
    FileDiff,
    FileStatus,
    Hunk,
    ReviewContext,
)

__all__ = [
    "BINARY_EXTENSIONS",
    "DiffIngestResult",
    "DiffSummary",
    "FileDiff",
    "FileStatus",
    "Hunk",
    "LOCKFILE_NAMES",
    "MINIFIED_SUFFIXES",
    "REDACTION_MARKER",
    "ReviewContext",
    "UnifiedDiffParser",
    "extract_enclosing_context",
    "is_binary_path",
    "is_lockfile_or_minified",
    "parse_diff",
    "parse_diff_file",
    "read_diff_file",
    "redact_diff_lines",
    "redact_secrets",
    "should_ignore_file",
    "validate_diff_size",
]
