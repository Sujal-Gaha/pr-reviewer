"""Unified diff parser with line interval mapping and secret sanitization."""

import logging
import re
from pathlib import Path
from typing import Any

from pr_reviewer.diff.filters import (
    is_binary_path,
    is_lockfile_or_minified,
    validate_diff_size,
)
from pr_reviewer.diff.redactor import REDACTION_MARKER, redact_secrets
from pr_reviewer.diff.schemas import (
    DiffIngestResult,
    DiffSummary,
    FileDiff,
    FileStatus,
    Hunk,
)
from pr_reviewer.errors import InvalidDiffError

logger = logging.getLogger(__name__)

# Hunk header regex: @@ -old_start[,old_lines] +new_start[,new_lines] @@ [enclosing_context]
_HUNK_HEADER_REGEX = re.compile(r"^@@\s*-(\d+)(?:,(\d+))?\s+\+(\d+)(?:,(\d+))?\s*@@(?:\s*(.*))?")

# File diff header regexes
_DIFF_GIT_REGEX = re.compile(r'^diff --git\s+(?:"([^"]+)"|(\S+))\s+(?:"([^"]+)"|(\S+))')
_OLD_FILE_REGEX = re.compile(r'^---\s+(?:"([^"]+)"|(\S+))')
_NEW_FILE_REGEX = re.compile(r'^\+\+\+\s+(?:"([^"]+)"|(\S+))')


def _clean_path(raw_path: str | None) -> str | None:
    """Normalize file path by stripping quotes, whitespace, and a/ or b/ prefixes."""
    if not raw_path:
        return None
    cleaned = raw_path.strip().strip('"').strip("'")
    if cleaned in ("/dev/null", "dev/null"):
        return None
    if cleaned.startswith("a/") or cleaned.startswith("b/"):
        return cleaned[2:]
    return cleaned


def _compute_intervals(lines: list[int]) -> list[tuple[int, int]]:
    """Compute contiguous intervals from a list of modified line numbers."""
    if not lines:
        return []
    sorted_lines = sorted(set(lines))
    intervals: list[tuple[int, int]] = []
    start = sorted_lines[0]
    end = start
    for line in sorted_lines[1:]:
        if line == end + 1:
            end = line
        else:
            intervals.append((start, end))
            start = line
            end = line
    intervals.append((start, end))
    return intervals


def _merge_intervals(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Merge overlapping or adjacent intervals into sorted non-overlapping intervals."""
    if not intervals:
        return []
    sorted_intervals = sorted(intervals, key=lambda x: (x[0], x[1]))
    merged: list[tuple[int, int]] = [sorted_intervals[0]]
    for start, end in sorted_intervals[1:]:
        last_start, last_end = merged[-1]
        if start <= last_end + 1:
            merged[-1] = (last_start, max(last_end, end))
        else:
            merged.append((start, end))
    return merged


def extract_enclosing_context(header_line: str) -> str | None:
    """Extract enclosing context (function, class, symbol) from a hunk header line."""
    match = _HUNK_HEADER_REGEX.match(header_line.strip())
    if match and match.group(5):
        context = match.group(5).strip()
        return context if context else None
    return None


class UnifiedDiffParser:
    """Robust parser for unified git diffs."""

    def __init__(self, max_size_kb: int = 1024, redact: bool = True) -> None:
        self.max_size_kb = max_size_kb
        self.redact = redact

    def parse(self, diff_text: str) -> DiffIngestResult:
        """Parse unified diff string into structured FileDiff objects."""
        if not diff_text or not diff_text.strip():
            return DiffIngestResult(
                diff_summary=DiffSummary(
                    total_files=0,
                    total_additions=0,
                    total_deletions=0,
                    has_binaries=False,
                    has_secrets_redacted=False,
                    file_summaries=[],
                ),
                files=[],
                is_empty=True,
                is_binary_only=False,
            )

        validate_diff_size(diff_text, max_size_kb=self.max_size_kb)

        raw_files = self._split_diff_files(diff_text)
        parsed_files: list[FileDiff] = []
        any_secrets_redacted = False
        any_binaries_encountered = False

        for raw_file in raw_files:
            file_diff, secrets_in_file = self._parse_file(raw_file)
            if file_diff is None:
                continue

            if file_diff.is_binary:
                any_binaries_encountered = True

            if secrets_in_file:
                any_secrets_redacted = True

            parsed_files.append(file_diff)

        is_empty = len(parsed_files) == 0
        is_binary_only = len(parsed_files) > 0 and all(f.is_binary for f in parsed_files)

        total_additions = sum(f.additions for f in parsed_files)
        total_deletions = sum(f.deletions for f in parsed_files)

        file_summaries: list[dict[str, Any]] = [
            {
                "filename": f.filename,
                "status": f.status,
                "additions": f.additions,
                "deletions": f.deletions,
                "is_binary": f.is_binary,
            }
            for f in parsed_files
        ]

        summary = DiffSummary(
            total_files=len(parsed_files),
            total_additions=total_additions,
            total_deletions=total_deletions,
            has_binaries=any_binaries_encountered,
            has_secrets_redacted=any_secrets_redacted,
            file_summaries=file_summaries,
        )

        return DiffIngestResult(
            diff_summary=summary,
            files=parsed_files,
            is_empty=is_empty,
            is_binary_only=is_binary_only,
        )

    def _split_diff_files(self, diff_text: str) -> list[list[str]]:
        """Split a unified diff into per-file chunks."""
        lines = diff_text.splitlines()
        chunks: list[list[str]] = []
        current_chunk: list[str] = []

        for line in lines:
            if line.startswith("diff --git "):
                if current_chunk:
                    chunks.append(current_chunk)
                current_chunk = [line]
            elif line.startswith("--- ") and not current_chunk:
                current_chunk = [line]
            elif (
                line.startswith("--- ") and current_chunk and any(c.startswith("+++ ") for c in current_chunk)
            ):
                # Another file starting without diff --git
                chunks.append(current_chunk)
                current_chunk = [line]
            else:
                if current_chunk or line.startswith("diff --git ") or line.startswith("--- "):
                    current_chunk.append(line)

        if current_chunk:
            chunks.append(current_chunk)

        return chunks

    def _parse_file(self, lines: list[str]) -> tuple[FileDiff | None, bool]:
        """Parse lines for a single file into FileDiff and return redaction status."""
        old_path: str | None = None
        new_path: str | None = None
        status: FileStatus = "modified"
        is_binary = False
        secrets_redacted = False

        header_end_idx = len(lines)
        for i, line in enumerate(lines):
            git_match = _DIFF_GIT_REGEX.match(line)
            if git_match:
                raw_old = git_match.group(1) or git_match.group(2)
                raw_new = git_match.group(3) or git_match.group(4)
                old_path = _clean_path(raw_old)
                new_path = _clean_path(raw_new)
                continue

            if line.startswith("old mode ") or line.startswith("new mode "):
                continue
            if line.startswith("new file mode "):
                status = "added"
                continue
            if line.startswith("deleted file mode "):
                status = "deleted"
                continue
            if line.startswith("rename from "):
                old_path = _clean_path(line[len("rename from ") :])
                status = "renamed"
                continue
            if line.startswith("rename to "):
                new_path = _clean_path(line[len("rename to ") :])
                status = "renamed"
                continue
            if "Binary files " in line or "GIT binary patch" in line:
                is_binary = True
                status = "binary"
                continue

            old_match = _OLD_FILE_REGEX.match(line)
            if old_match:
                raw_old = old_match.group(1) or old_match.group(2) or line[4:].strip()
                cleaned_val = raw_old.strip().strip('"').strip("'")
                if cleaned_val in ("/dev/null", "dev/null"):
                    old_path = None
                    status = "added"
                else:
                    parsed_old = _clean_path(raw_old)
                    if parsed_old is not None:
                        old_path = parsed_old
                continue

            new_match = _NEW_FILE_REGEX.match(line)
            if new_match:
                raw_new = new_match.group(1) or new_match.group(2) or line[4:].strip()
                cleaned_val = raw_new.strip().strip('"').strip("'")
                if cleaned_val in ("/dev/null", "dev/null"):
                    new_path = None
                    status = "deleted"
                else:
                    parsed_new = _clean_path(raw_new)
                    if parsed_new is not None:
                        new_path = parsed_new
                continue

            if line.startswith("@@"):
                header_end_idx = i
                break

        if status == "added" or (old_path is None and new_path is not None):
            old_path = None
            status = "added"
        elif status == "deleted" or (new_path is None and old_path is not None):
            new_path = None
            status = "deleted"

        filename = (old_path or "unknown") if status == "deleted" else (new_path or old_path or "unknown")

        # Check binary by file extension
        if is_binary_path(filename) or (old_path and is_binary_path(old_path)):
            is_binary = True
            status = "binary"

        # Filter lockfiles and minified files completely
        if is_lockfile_or_minified(filename) or (old_path and is_lockfile_or_minified(old_path)):
            return None, False

        # If binary, skip parsing hunks
        if is_binary:
            return (
                FileDiff(
                    filename=filename,
                    old_path=old_path,
                    new_path=new_path,
                    status="binary",
                    is_binary=True,
                    additions=0,
                    deletions=0,
                    hunks=[],
                    modified_lines=[],
                    modified_intervals=[],
                ),
                False,
            )

        # Parse hunks
        hunks: list[Hunk] = []
        all_modified_lines: list[int] = []
        deletion_anchors: list[tuple[int, int]] = []
        file_additions = 0
        file_deletions = 0

        hunk_lines_raw = lines[header_end_idx:]
        hunk_chunks = self._split_hunk_chunks(hunk_lines_raw)

        for chunk in hunk_chunks:
            if not chunk:
                continue
            header_line = chunk[0]
            body_lines = chunk[1:]

            hunk_meta = self._parse_hunk_header_safe(header_line)
            if hunk_meta is None:
                # Malformed hunk header recovery
                logger.warning("Recovering from malformed hunk header: %s", header_line)
                old_start, old_lines, new_start, new_lines = 1, 0, 1, len(body_lines)
                enclosing_context = None
            else:
                old_start, old_lines, new_start, new_lines, enclosing_context = hunk_meta

            # Compute line numbers
            curr_new = new_start
            curr_old = old_start
            hunk_modified_lines: list[int] = []
            sanitized_body_lines: list[str] = []
            in_private_key = False

            for bline in body_lines:
                line_to_process = bline
                is_add_line = bline.startswith("+") and not bline.startswith("+++ ")
                is_del_line = bline.startswith("-") and not bline.startswith("--- ")
                is_change_line = is_add_line or is_del_line

                if self.redact and is_change_line:
                    prefix = bline[0]
                    content = bline[1:]
                    indent = len(content) - len(content.lstrip())
                    indent_str = content[:indent]

                    if "-----BEGIN " in bline and "PRIVATE KEY-----" in bline:
                        if "-----END " not in bline:
                            in_private_key = True
                        redacted_text, had_secret = redact_secrets(bline)
                        line_to_process = redacted_text
                        secrets_redacted = True
                    elif in_private_key:
                        if "-----END " in bline and "PRIVATE KEY-----" in bline:
                            in_private_key = False
                            redacted_text, had_secret = redact_secrets(bline)
                            line_to_process = redacted_text
                        else:
                            line_to_process = f"{prefix}{indent_str}{REDACTION_MARKER}"
                        secrets_redacted = True
                    else:
                        redacted_text, had_secret = redact_secrets(bline)
                        if had_secret:
                            secrets_redacted = True
                            line_to_process = redacted_text

                sanitized_body_lines.append(line_to_process)

                if is_add_line:
                    file_additions += 1
                    hunk_modified_lines.append(curr_new)
                    all_modified_lines.append(curr_new)
                    curr_new += 1
                elif is_del_line:
                    file_deletions += 1
                    curr_old += 1
                elif bline.startswith(" "):
                    curr_new += 1
                    curr_old += 1
                elif bline.startswith("\\"):
                    # e.g. \ No newline at end of file
                    continue
                else:
                    # Malformed body line: advance safely
                    curr_new += 1

            if not hunk_modified_lines:
                anchor = max(1, new_start)
                deletion_anchors.append((anchor, anchor))

            hunk = Hunk(
                old_start=old_start,
                old_lines=old_lines,
                new_start=new_start,
                new_lines=new_lines,
                lines=sanitized_body_lines,
                enclosing_context=enclosing_context,
            )
            hunks.append(hunk)

        modified_intervals = _compute_intervals(all_modified_lines)
        if deletion_anchors:
            modified_intervals.extend(deletion_anchors)
        modified_intervals = _merge_intervals(modified_intervals)

        return (
            FileDiff(
                filename=filename,
                old_path=old_path,
                new_path=new_path,
                status=status,
                is_binary=False,
                additions=file_additions,
                deletions=file_deletions,
                hunks=hunks,
                modified_lines=sorted(set(all_modified_lines)),
                modified_intervals=modified_intervals,
            ),
            secrets_redacted,
        )

    def _split_hunk_chunks(self, lines: list[str]) -> list[list[str]]:
        """Split body lines into per-hunk chunks starting with @@."""
        hunks: list[list[str]] = []
        current_hunk: list[str] = []

        for line in lines:
            if line.startswith("@@"):
                if current_hunk:
                    hunks.append(current_hunk)
                current_hunk = [line]
            else:
                if current_hunk:
                    current_hunk.append(line)

        if current_hunk:
            hunks.append(current_hunk)

        return hunks

    def _parse_hunk_header_safe(self, header: str) -> tuple[int, int, int, int, str | None] | None:
        """Parse hunk header safely, returning (old_start, old_lines, new_start, new_lines, context)."""
        match = _HUNK_HEADER_REGEX.match(header.strip())
        if not match:
            return None

        try:
            old_start = int(match.group(1))
            old_lines = int(match.group(2)) if match.group(2) is not None else 1
            new_start = int(match.group(3))
            new_lines = int(match.group(4)) if match.group(4) is not None else 1
            raw_context = match.group(5)
            enclosing = raw_context.strip() if raw_context and raw_context.strip() else None
            return old_start, old_lines, new_start, new_lines, enclosing
        except (ValueError, TypeError):
            return None


def parse_diff(
    diff_text: str,
    max_size_kb: int = 1024,
    redact: bool = True,
) -> DiffIngestResult:
    """Parse unified diff with secret scrubbing, size checks, and binary/lockfile filters."""
    parser = UnifiedDiffParser(max_size_kb=max_size_kb, redact=redact)
    return parser.parse(diff_text)


def read_diff_file(
    file_path: str | Path,
    max_size_kb: int = 1024,
    redact: bool = True,
) -> DiffIngestResult:
    """Read a unified diff file from disk, validate existence, and parse."""
    path = Path(file_path)
    if not path.is_file():
        raise InvalidDiffError(f"Diff file not found: {file_path}")
    try:
        content = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise InvalidDiffError(f"Diff file is not valid UTF-8 text: {exc}") from exc
    return parse_diff(content, max_size_kb=max_size_kb, redact=redact)


parse_diff_file = read_diff_file
