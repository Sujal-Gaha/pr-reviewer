"""Programmatic location validation ensuring findings strictly reference modified diff intervals."""

import logging
from collections.abc import Sequence

from pr_reviewer.diff.schemas import FileDiff
from pr_reviewer.schemas.findings import FindingDraft

logger = logging.getLogger(__name__)


def _normalize_path(path: str | None) -> str:
    """Normalize file path for consistent matching across diff headers and LLM citations."""
    if not path:
        return ""
    cleaned = path.strip().strip('"').strip("'")
    if cleaned.startswith("./"):
        cleaned = cleaned[2:]
    if cleaned.startswith("a/") or cleaned.startswith("b/"):
        cleaned = cleaned[2:]
    return cleaned


class LocationValidator:
    """Validates finding line coordinates against actual modified diff intervals.

    Remediates DoD #1 and Audit Gap 1:
    - Retains valid findings citing modified lines.
    - Clamps ranges to actual modified lines if they partially include context.
    - Reclassifies findings citing unchanged context lines in a hunk to line 0 (file-level note).
    - Prunes hallucinated line citations falling outside diff hunks or nonexistent files.
    """

    def __init__(self, clamp_to_intervals: bool = True, reclassify_context: bool = True) -> None:
        self.clamp_to_intervals = clamp_to_intervals
        self.reclassify_context = reclassify_context
        self.last_pruned_count: int = 0
        self.last_clamped_count: int = 0

    def validate_findings(
        self,
        findings: Sequence[FindingDraft],
        file_diffs: Sequence[FileDiff],
    ) -> list[FindingDraft]:
        """Validate, clamp, reclassify, or prune a collection of finding drafts."""
        self.last_pruned_count = 0
        self.last_clamped_count = 0

        if not findings or not file_diffs:
            return []

        # Index file diffs by normalized path and basename fallback
        file_map: dict[str, FileDiff] = {}
        basename_map: dict[str, list[FileDiff]] = {}

        for fd in file_diffs:
            norm_name = _normalize_path(fd.filename)
            file_map[norm_name] = fd
            if fd.new_path:
                file_map[_normalize_path(fd.new_path)] = fd
            if fd.old_path:
                file_map[_normalize_path(fd.old_path)] = fd

            base = norm_name.split("/")[-1]
            basename_map.setdefault(base, []).append(fd)

        validated: list[FindingDraft] = []

        for draft in findings:
            target_diff = self._match_file_diff(draft.file_path, file_map, basename_map)
            if target_diff is None:
                self.last_pruned_count += 1
                logger.warning(
                    "Pruning finding citing nonexistent file in diff: %s (title=%r)",
                    draft.file_path,
                    draft.title,
                )
                continue

            # Binary files cannot have valid line citations
            if target_diff.is_binary:
                if draft.line_start != 0 or draft.line_end != 0:
                    validated.append(
                        draft.model_copy(
                            update={
                                "line_start": 0,
                                "line_end": 0,
                                "description": (f"[File-level note for binary change] {draft.description}"),
                            }
                        )
                    )
                else:
                    validated.append(draft)
                continue

            # Case 1: Already file-level note (line 0)
            if draft.line_start == 0 and draft.line_end == 0:
                validated.append(draft)
                continue

            # Case 2: Check overlap with modified lines
            overlapping_modified = [
                line
                for line in range(draft.line_start, draft.line_end + 1)
                if target_diff.is_line_modified(line)
            ]

            if overlapping_modified:
                # Valid citation touching modified lines
                if self.clamp_to_intervals:
                    clamped_start = min(overlapping_modified)
                    clamped_end = max(overlapping_modified)
                    if clamped_start != draft.line_start or clamped_end != draft.line_end:
                        self.last_clamped_count += 1
                        logger.info(
                            "Clamping finding lines from %d-%d to %d-%d for %s",
                            draft.line_start,
                            draft.line_end,
                            clamped_start,
                            clamped_end,
                            draft.file_path,
                        )
                        validated.append(
                            draft.model_copy(
                                update={
                                    "line_start": clamped_start,
                                    "line_end": clamped_end,
                                }
                            )
                        )
                    else:
                        validated.append(draft)
                else:
                    validated.append(draft)
                continue

            # Case 3: Line does not touch modified lines. Check if it falls within hunk context
            is_in_hunk_context = self._is_within_hunk_context(draft.line_start, draft.line_end, target_diff)

            if is_in_hunk_context and self.reclassify_context:
                logger.info(
                    "Reclassifying finding citing unchanged context lines %d-%d to line 0: %s",
                    draft.line_start,
                    draft.line_end,
                    draft.title,
                )
                context_prefix = (
                    f"[Context note: originally cited line(s) {draft.line_start}-{draft.line_end} "
                    "in unchanged context] "
                )
                validated.append(
                    draft.model_copy(
                        update={
                            "line_start": 0,
                            "line_end": 0,
                            "description": f"{context_prefix}{draft.description}",
                        }
                    )
                )
                continue

            # Case 4: Hallucinated line citation outside diff hunks
            self.last_pruned_count += 1
            logger.warning(
                "Pruning hallucinated finding citing out-of-hunk line(s) %d-%d in %s: %s",
                draft.line_start,
                draft.line_end,
                draft.file_path,
                draft.title,
            )

        return validated

    def validate_findings_with_stats(
        self,
        findings: Sequence[FindingDraft],
        file_diffs: Sequence[FileDiff],
    ) -> tuple[list[FindingDraft], int, int]:
        """Validate findings and return (validated_findings, pruned_count, clamped_count)."""
        validated = self.validate_findings(findings, file_diffs)
        return validated, self.last_pruned_count, self.last_clamped_count

    def _match_file_diff(
        self,
        file_path: str,
        file_map: dict[str, FileDiff],
        basename_map: dict[str, list[FileDiff]],
    ) -> FileDiff | None:
        """Find the matching FileDiff for a finding file path."""
        norm = _normalize_path(file_path)
        if norm in file_map:
            return file_map[norm]

        base = norm.split("/")[-1]
        matches = basename_map.get(base, [])
        if len(matches) == 1:
            return matches[0]

        return None

    def _is_within_hunk_context(
        self,
        line_start: int,
        line_end: int,
        file_diff: FileDiff,
    ) -> bool:
        """Check if any line in the range falls within any hunk's visible context span."""
        for hunk in file_diff.hunks:
            hunk_start = hunk.new_start
            hunk_end = hunk.new_start + max(1, hunk.new_lines) - 1
            if line_start <= hunk_end and line_end >= hunk_start:
                return True
        return False


def validate_finding_locations(
    findings: Sequence[FindingDraft],
    file_diffs: Sequence[FileDiff],
) -> list[FindingDraft]:
    """Functional convenience wrapper around LocationValidator."""
    validator = LocationValidator()
    return validator.validate_findings(findings, file_diffs)
