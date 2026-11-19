"""Tests for fingerprint deduplication and severity ranking engine."""

from pr_reviewer.engine.dedup import deduplicate_and_rank_findings
from pr_reviewer.schemas.findings import FindingCategory, FindingDraft, Severity


def test_deduplication_exact_duplicates_merged() -> None:
    """Exact identical findings from multiple runs/specialists are merged."""
    f1 = FindingDraft(
        category=FindingCategory.CORRECTNESS,
        severity=Severity.HIGH,
        file_path="src/service.py",
        line_start=15,
        line_end=15,
        title="Uncaught ValueError in parse_date",
        description="parse_date raises ValueError when given empty string",
        suggestion="Add try/except block",
    )
    f2 = FindingDraft(
        category=FindingCategory.CORRECTNESS,
        severity=Severity.HIGH,
        file_path="src/service.py",
        line_start=15,
        line_end=15,
        title="Uncaught ValueError in parse_date",
        description="parse_date raises ValueError when given empty string",
        suggestion="Add try/except block",
    )

    deduped = deduplicate_and_rank_findings([f1, f2])
    assert len(deduped) == 1
    assert deduped[0].title == "Uncaught ValueError in parse_date"
    assert deduped[0].severity == Severity.HIGH


def test_deduplication_fuzzy_proximity_and_highest_severity() -> None:
    """Findings within 3 lines with similar titles are merged, preserving highest severity."""
    # Finding 1: Correctness flagged as MEDIUM at lines 20..21
    f1 = FindingDraft(
        category=FindingCategory.CORRECTNESS,
        severity=Severity.MEDIUM,
        file_path="src/auth.py",
        line_start=20,
        line_end=21,
        title="Missing token expiration validation",
        description="Token expiration is not checked before processing",
        suggestion="Verify exp claim",
    )
    # Finding 2: Security flagged as CRITICAL at line 22 (distance <= 3 lines)
    f2 = FindingDraft(
        category=FindingCategory.SECURITY,
        severity=Severity.CRITICAL,
        file_path="src/auth.py",
        line_start=22,
        line_end=23,
        title="Missing token expiration verification allows expired tokens",
        description="Expired authentication tokens can bypass authorization gates",
        suggestion="Check exp timestamp against current UTC time",
    )

    deduped = deduplicate_and_rank_findings([f1, f2])
    assert len(deduped) == 1
    # Highest severity (CRITICAL) must be preserved
    assert deduped[0].severity == Severity.CRITICAL
    # Category of higher severity finding must be preserved
    assert deduped[0].category == FindingCategory.SECURITY
    # Line span encompasses both
    assert deduped[0].line_start == 20
    assert deduped[0].line_end == 23


def test_deduplication_distinct_findings_kept_separate() -> None:
    """Findings far apart (> 3 lines) or with completely different subjects are not merged."""
    f1 = FindingDraft(
        category=FindingCategory.CORRECTNESS,
        severity=Severity.HIGH,
        file_path="src/auth.py",
        line_start=10,
        line_end=11,
        title="Off-by-one loop index",
        description="Loop overshoots array length",
    )
    f2 = FindingDraft(
        category=FindingCategory.SECURITY,
        severity=Severity.HIGH,
        file_path="src/auth.py",
        line_start=50,
        line_end=51,
        title="Hardcoded credentials",
        description="Scrubbed secret found",
    )
    f3 = FindingDraft(
        category=FindingCategory.MAINTAINABILITY,
        severity=Severity.LOW,
        file_path="src/other.py",
        line_start=10,
        line_end=11,
        title="Missing docstring",
        description="Function needs documentation",
    )

    deduped = deduplicate_and_rank_findings([f1, f2, f3])
    assert len(deduped) == 3


def test_deduplication_strict_severity_ranking_order() -> None:
    """Findings are returned in strict descending order of severity."""
    f_info = FindingDraft(
        category=FindingCategory.MAINTAINABILITY,
        severity=Severity.INFO,
        file_path="a.py",
        line_start=1,
        line_end=1,
        title="Info finding",
        description="Note",
    )
    f_low = FindingDraft(
        category=FindingCategory.MAINTAINABILITY,
        severity=Severity.LOW,
        file_path="b.py",
        line_start=1,
        line_end=1,
        title="Low finding",
        description="Note",
    )
    f_med = FindingDraft(
        category=FindingCategory.CORRECTNESS,
        severity=Severity.MEDIUM,
        file_path="c.py",
        line_start=1,
        line_end=1,
        title="Medium finding",
        description="Note",
    )
    f_high = FindingDraft(
        category=FindingCategory.CORRECTNESS,
        severity=Severity.HIGH,
        file_path="d.py",
        line_start=1,
        line_end=1,
        title="High finding",
        description="Note",
    )
    f_crit = FindingDraft(
        category=FindingCategory.SECURITY,
        severity=Severity.CRITICAL,
        file_path="e.py",
        line_start=1,
        line_end=1,
        title="Critical finding",
        description="Note",
    )

    # Supply in arbitrary order
    deduped = deduplicate_and_rank_findings([f_low, f_crit, f_info, f_high, f_med])

    assert len(deduped) == 5
    severities = [f.severity for f in deduped]
    assert severities == [
        Severity.CRITICAL,
        Severity.HIGH,
        Severity.MEDIUM,
        Severity.LOW,
        Severity.INFO,
    ]


def test_deduplication_empty_input() -> None:
    """Empty list returns empty list."""
    assert deduplicate_and_rank_findings([]) == []
