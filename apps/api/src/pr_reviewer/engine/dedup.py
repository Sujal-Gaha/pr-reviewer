"""Fingerprint deduplication and severity ranking for review findings."""

import difflib
import logging
import re
from collections.abc import Sequence

from pr_reviewer.schemas.findings import FindingDraft

logger = logging.getLogger(__name__)

_WORD_REGEX = re.compile(r"\w+")


def _tokenize_title(title: str) -> set[str]:
    """Extract lowercase word tokens from a title string."""
    return set(_WORD_REGEX.findall(title.lower()))


def _compute_title_similarity(title1: str, title2: str) -> float:
    """Compute combined title similarity using Jaccard token overlap and sequence ratio."""
    t1_clean = title1.strip().lower()
    t2_clean = title2.strip().lower()

    if t1_clean == t2_clean:
        return 1.0

    seq_ratio = difflib.SequenceMatcher(None, t1_clean, t2_clean).ratio()

    tokens1 = _tokenize_title(t1_clean)
    tokens2 = _tokenize_title(t2_clean)

    if not tokens1 or not tokens2:
        return seq_ratio

    union = tokens1 | tokens2
    intersection = tokens1 & tokens2
    jaccard = len(intersection) / len(union) if union else 0.0

    return max(seq_ratio, jaccard)


def _are_findings_mergeable(f1: FindingDraft, f2: FindingDraft) -> bool:
    """Check if two findings represent duplicate or overlapping issues."""
    # 1. Must cite the same file
    if f1.file_path.strip().lstrip("./") != f2.file_path.strip().lstrip("./"):
        return False

    # 2. Location proximity check
    f1_is_file = f1.line_start == 0 and f1.line_end == 0
    f2_is_file = f2.line_start == 0 and f2.line_end == 0

    if f1_is_file and f2_is_file:
        distance = 0
    elif f1_is_file != f2_is_file:
        # One is file-level and one has line coordinates: only merge if titles are nearly identical
        sim = _compute_title_similarity(f1.title, f2.title)
        return sim >= 0.8
    else:
        # Both have line coordinates: compute line distance
        distance = max(
            0, max(f1.line_start, f2.line_start) - min(f1.line_end, f2.line_end)
        )
        if distance > 3:
            return False

    # 3. Category & title similarity
    similarity = _compute_title_similarity(f1.title, f2.title)

    if f1.category == f2.category:
        # Same specialist category: merge if title similarity >= 0.4
        return similarity >= 0.4

    # Different specialist categories: merge if high cross-specialty title similarity >= 0.65
    return similarity >= 0.65


def _merge_cluster(cluster: list[FindingDraft]) -> FindingDraft:
    """Merge a cluster of duplicate/overlapping findings into a single consolidated finding."""
    if len(cluster) == 1:
        return cluster[0]

    # 1. Determine highest severity
    highest_severity = max(f.severity for f in cluster)
    highest_sev_findings = [f for f in cluster if f.severity == highest_severity]

    # 2. Select primary finding (highest severity, longest title/description)
    primary = max(highest_sev_findings, key=lambda f: len(f.title) + len(f.description))

    # 3. Combine descriptions if other findings offer distinct explanations
    combined_desc = primary.description
    seen_descs = {primary.description.strip().lower()}

    for f in cluster:
        clean_desc = f.description.strip().lower()
        if clean_desc not in seen_descs and len(clean_desc) > 20:
            seen_descs.add(clean_desc)
            combined_desc += (
                f"\n\n[Additional Note ({f.category.value})]: {f.description}"
            )

    # 4. Best suggestion and code snippet
    suggestion = primary.suggestion
    if not suggestion:
        for f in cluster:
            if f.suggestion:
                suggestion = f.suggestion
                break

    snippet = primary.code_snippet
    if not snippet:
        for f in cluster:
            if f.code_snippet:
                snippet = f.code_snippet
                break

    # 5. Encompassing line bounds (if line-anchored)
    line_starts = [f.line_start for f in cluster if f.line_start > 0]
    line_ends = [f.line_end for f in cluster if f.line_end > 0]

    if line_starts and line_ends:
        final_start = min(line_starts)
        final_end = max(line_ends)
    else:
        final_start = 0
        final_end = 0

    return FindingDraft(
        category=primary.category,
        severity=highest_severity,
        file_path=primary.file_path,
        line_start=final_start,
        line_end=final_end,
        title=primary.title,
        description=combined_desc,
        suggestion=suggestion,
        code_snippet=snippet,
    )


def deduplicate_and_rank_findings(
    findings: Sequence[FindingDraft],
) -> list[FindingDraft]:
    """Deduplicate findings using fuzzy proximity and sort in strict descending order of severity.

    - Clusters findings citing the same file within 3 lines proximity and title similarity.
    - Preserves highest severity rating across merged duplicates.
    - Sorts deduplicated findings in strict descending severity order (critical > high > ...).
    """
    if not findings:
        return []

    # Disjoint-set clustering
    clusters: list[list[FindingDraft]] = []

    for draft in findings:
        matched_cluster = None
        for cluster in clusters:
            # Check against representative of the cluster
            if any(_are_findings_mergeable(draft, existing) for existing in cluster):
                matched_cluster = cluster
                break

        if matched_cluster is not None:
            matched_cluster.append(draft)
        else:
            clusters.append([draft])

    # Merge each cluster into a single finding
    merged_findings = [_merge_cluster(cluster) for cluster in clusters]

    # Sort in strict descending order of severity with deterministic secondary keys
    merged_findings.sort(
        key=lambda f: (-f.severity.rank, f.file_path, f.line_start, f.title)
    )

    return merged_findings
