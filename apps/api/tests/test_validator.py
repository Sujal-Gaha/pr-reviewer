"""Tests for LocationValidator and programmatic line coordinate validation."""

from pr_reviewer.diff.schemas import FileDiff, Hunk
from pr_reviewer.engine.validator import LocationValidator, validate_finding_locations
from pr_reviewer.schemas.findings import FindingCategory, FindingDraft, Severity


def _create_sample_diff() -> list[FileDiff]:
    """Create sample parsed FileDiffs with known modified intervals and hunks."""
    # File 1: app.py has modified lines 10..15 and 30..32
    # Hunk 1 covers lines 5..20 (context 5..9 and 16..20, modified 10..15)
    # Hunk 2 covers lines 28..35 (context 28..29 and 33..35, modified 30..32)
    hunk1 = Hunk(
        old_start=5,
        old_lines=16,
        new_start=5,
        new_lines=16,
        lines=[" context"] * 5 + ["+added"] * 6 + [" context"] * 5,
    )
    hunk2 = Hunk(
        old_start=28,
        old_lines=8,
        new_start=28,
        new_lines=8,
        lines=[" context"] * 2 + ["+added"] * 3 + [" context"] * 3,
    )
    file1 = FileDiff(
        filename="src/app.py",
        status="modified",
        hunks=[hunk1, hunk2],
        modified_lines=[10, 11, 12, 13, 14, 15, 30, 31, 32],
        modified_intervals=[(10, 15), (30, 32)],
    )

    # File 2: Binary file
    file2 = FileDiff(
        filename="assets/logo.png",
        status="modified",
        is_binary=True,
    )

    return [file1, file2]


def test_location_validation_filters_hallucinated_lines() -> None:
    """Remediates DoD #1 & Gap 1: filters hallucinated line citations outside the diff."""
    file_diffs = _create_sample_diff()
    validator = LocationValidator()

    findings = [
        # 1. Exactly on modified lines (valid)
        FindingDraft(
            category=FindingCategory.CORRECTNESS,
            severity=Severity.HIGH,
            file_path="src/app.py",
            line_start=11,
            line_end=12,
            title="Valid modified line finding",
            description="True bug on modified line",
        ),
        # 2. Hallucinated line far outside any hunk (should be pruned!)
        FindingDraft(
            category=FindingCategory.SECURITY,
            severity=Severity.CRITICAL,
            file_path="src/app.py",
            line_start=999,
            line_end=1000,
            title="Hallucinated finding",
            description="LLM hallucinated line 999 which does not exist in any diff hunk",
        ),
        # 3. Nonexistent file not in diff (should be pruned!)
        FindingDraft(
            category=FindingCategory.MAINTAINABILITY,
            severity=Severity.LOW,
            file_path="src/other_file.py",
            line_start=10,
            line_end=12,
            title="Nonexistent file finding",
            description="File was not touched in this diff",
        ),
    ]

    validated = validator.validate_findings(findings, file_diffs)

    # Only finding 1 should remain; findings 2 and 3 must be strictly pruned
    assert len(validated) == 1
    assert validated[0].title == "Valid modified line finding"
    assert validated[0].line_start == 11
    assert validated[0].line_end == 12


def test_location_validation_clamps_overlapping_ranges() -> None:
    """Findings partially citing context lines are clamped to the exact modified lines."""
    file_diffs = _create_sample_diff()
    validator = LocationValidator()

    # Finding cites lines 8..14. Lines 8..9 are context, 10..14 are modified.
    finding = FindingDraft(
        category=FindingCategory.CORRECTNESS,
        severity=Severity.MEDIUM,
        file_path="src/app.py",
        line_start=8,
        line_end=14,
        title="Partially overlapping finding",
        description="Starts in context, ends in modified lines",
    )

    validated = validator.validate_findings([finding], file_diffs)
    assert len(validated) == 1
    # Clamped to actual modified lines (10..14)
    assert validated[0].line_start == 10
    assert validated[0].line_end == 14


def test_location_validation_reclassifies_unchanged_context_lines() -> None:
    """Findings citing unchanged context lines in a hunk are reclassified to line 0."""
    file_diffs = _create_sample_diff()
    validator = LocationValidator()

    # Lines 6..8 are inside Hunk 1 (lines 5..20) but are unmodified context lines
    finding = FindingDraft(
        category=FindingCategory.MAINTAINABILITY,
        severity=Severity.INFO,
        file_path="src/app.py",
        line_start=6,
        line_end=8,
        title="Context-only observation",
        description="This function should be refactored",
    )

    validated = validator.validate_findings([finding], file_diffs)
    assert len(validated) == 1
    # Reclassified to line 0 (file-level note)
    assert validated[0].line_start == 0
    assert validated[0].line_end == 0
    assert "[Context note:" in validated[0].description


def test_location_validation_preserves_legitimate_file_level_findings() -> None:
    """Line 0 findings for valid files in diff are preserved as file-level notes."""
    file_diffs = _create_sample_diff()
    finding = FindingDraft(
        category=FindingCategory.MAINTAINABILITY,
        severity=Severity.LOW,
        file_path="src/app.py",
        line_start=0,
        line_end=0,
        title="File-level architecture review",
        description="Overall module structure looks clean",
    )

    validated = validate_finding_locations([finding], file_diffs)
    assert len(validated) == 1
    assert validated[0].line_start == 0
    assert validated[0].line_end == 0


def test_location_validation_handles_binary_files() -> None:
    """Binary files reclassify line citations to line 0 with binary note."""
    file_diffs = _create_sample_diff()
    finding = FindingDraft(
        category=FindingCategory.SECURITY,
        severity=Severity.LOW,
        file_path="assets/logo.png",
        line_start=5,
        line_end=5,
        title="Binary asset check",
        description="Exif data should be stripped",
    )

    validated = validate_finding_locations([finding], file_diffs)
    assert len(validated) == 1
    assert validated[0].line_start == 0
    assert validated[0].line_end == 0
    assert "binary" in validated[0].description.lower()


def test_location_validation_path_normalization() -> None:
    """Normalized paths (stripping 'a/', 'b/', './') match accurately."""
    file_diffs = _create_sample_diff()
    finding = FindingDraft(
        category=FindingCategory.CORRECTNESS,
        severity=Severity.HIGH,
        file_path="b/src/app.py",
        line_start=30,
        line_end=31,
        title="Path with b/ prefix",
        description="Matches src/app.py",
    )

    validated = validate_finding_locations([finding], file_diffs)
    assert len(validated) == 1
    assert validated[0].line_start == 30
    assert validated[0].line_end == 31


def test_location_validation_empty_inputs() -> None:
    """Empty findings or empty diffs return empty lists gracefully."""
    file_diffs = _create_sample_diff()
    assert validate_finding_locations([], file_diffs) == []
    assert (
        validate_finding_locations(
            [
                FindingDraft(
                    category=FindingCategory.CORRECTNESS,
                    severity=Severity.HIGH,
                    file_path="app.py",
                    line_start=1,
                    line_end=1,
                    title="T",
                    description="D",
                )
            ],
            [],
        )
        == []
    )
