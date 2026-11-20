"""Tests for static analysis runner, capability detection, standalone fallback, and finding correlation."""

import tempfile
from pathlib import Path
from unittest.mock import patch

from pr_reviewer.diff.schemas import FileDiff, Hunk
from pr_reviewer.schemas.findings import FindingCategory, FindingDraft, Severity
from pr_reviewer.static_analysis.correlator import FindingCorrelator
from pr_reviewer.static_analysis.runner import StaticAnalysisAlert, StaticAnalysisRunner


def test_capability_detection_discovers_installed_tools() -> None:
    """StaticAnalysisRunner uses shutil.which to detect installed linters."""
    runner = StaticAnalysisRunner()
    # ruff is installed in the uv virtualenv
    assert runner.has_ruff() is True

    # Nonexistent binary returns False without raising
    runner_fake = StaticAnalysisRunner(
        ruff_path="/nonexistent/tool/ruff",
        bandit_path="/nonexistent/tool/bandit",
    )
    assert runner_fake.has_ruff() is False
    assert runner_fake.has_bandit() is False


def test_standalone_staging_pads_newlines_to_match_diff_coordinates() -> None:
    """Gap 4: Standalone diff staging pads preceding lines so staged coordinates match diff new_start."""
    runner = StaticAnalysisRunner()

    hunk = Hunk(
        old_start=1,
        old_lines=0,
        new_start=20,
        new_lines=3,
        lines=[
            "+def vulnerable_func():",
            "+    pass",
            "+    return 42",
        ],
    )
    fd = FileDiff(
        filename="auth/service.py",
        status="modified",
        hunks=[hunk],
        modified_lines=[20, 21, 22],
        modified_intervals=[(20, 22)],
    )

    with tempfile.TemporaryDirectory() as td:
        temp_dir = Path(td)
        staged = runner._stage_standalone_files(temp_dir, [fd])

        assert staged == ["auth/service.py"]
        staged_file = temp_dir / "auth/service.py"
        assert staged_file.exists()

        content = staged_file.read_text(encoding="utf-8")
        lines = content.splitlines()

        # Lines 1..19 must be blank padding
        assert len(lines) >= 22
        for i in range(19):
            assert lines[i] == ""

        # Line 20 (0-indexed line 19) is the first added line
        assert lines[19] == "def vulnerable_func():"
        assert lines[20] == "    pass"
        assert lines[21] == "    return 42"


def test_run_ruff_real_execution(tmp_path: Path) -> None:
    """Ruff runner executes real ruff on staged python file and parses JSON alerts."""
    runner = StaticAnalysisRunner()
    if not runner.has_ruff():
        return

    # Create a python file with intentional lint issue (unused import)
    py_file = tmp_path / "sample.py"
    py_file.write_text(
        "import sys\nimport os\n\ndef run():\n    return 1\n", encoding="utf-8"
    )

    alerts = runner.run_ruff(tmp_path, ["sample.py"])
    assert len(alerts) > 0
    unused_alerts = [a for a in alerts if a.rule_code in ("F401", "I001")]
    assert len(unused_alerts) > 0
    first = unused_alerts[0]
    assert first.tool == "ruff"
    assert first.file_path == "sample.py"
    assert first.line_number in (1, 2)


def test_run_bandit_json_parsing() -> None:
    """Bandit runner parses bandit JSON output correctly."""
    runner = StaticAnalysisRunner(bandit_path="/usr/bin/bandit")

    mock_json = """{
        "results": [
            {
                "test_id": "B105",
                "issue_text": "Possible hardcoded password: 'secret_value'",
                "filename": "/tmp/staged/config.py",
                "line_number": 15,
                "col_offset": 8,
                "issue_severity": "HIGH",
                "issue_confidence": "HIGH"
            }
        ]
    }"""

    with patch("subprocess.run") as mock_run:
        mock_run.return_value.returncode = 1
        mock_run.return_value.stdout = mock_json
        mock_run.return_value.stderr = ""

        with patch.object(runner, "has_bandit", return_value=True):
            alerts = runner.run_bandit(Path("/tmp/staged"), ["config.py"])

    assert len(alerts) == 1
    a = alerts[0]
    assert a.tool == "bandit"
    assert a.rule_code == "B105"
    assert a.line_number == 15
    assert a.severity == Severity.HIGH
    assert a.file_path == "config.py"


def test_finding_correlator_matches_alert_and_upgrades_confidence() -> None:
    """FindingCorrelator links static analysis alerts to findings, setting tool and confidence=1.0."""
    correlator = FindingCorrelator(proximity_tolerance_lines=2)

    findings = [
        FindingDraft(
            category=FindingCategory.SECURITY,
            severity=Severity.MEDIUM,
            file_path="src/auth.py",
            line_start=14,
            line_end=16,
            title="Potential Hardcoded Token",
            description="The authentication module seems to declare a static token.",
            confidence_score=0.8,
        ),
        FindingDraft(
            category=FindingCategory.MAINTAINABILITY,
            severity=Severity.LOW,
            file_path="src/utils.py",
            line_start=5,
            line_end=8,
            title="Function Too Complex",
            description="High cyclomatic complexity.",
            confidence_score=0.8,
        ),
    ]

    alerts = [
        StaticAnalysisAlert(
            tool="bandit",
            rule_code="B105",
            file_path="src/auth.py",
            line_number=15,
            message="Possible hardcoded password 'secret'",
            severity=Severity.HIGH,
        )
    ]

    correlated, matched_alerts = correlator.correlate(findings, alerts)

    assert len(matched_alerts) == 1
    assert len(correlated) == 2

    # Finding 1 is corroborated: confidence promoted to 1.0, severity upgraded to HIGH
    f1 = correlated[0]
    assert f1.corroborated_by_tool == "bandit"
    assert f1.confidence_score == 1.0
    assert f1.severity == Severity.HIGH
    assert "[Corroborated by bandit]" in f1.description

    # Finding 2 is not corroborated
    f2 = correlated[1]
    assert f2.corroborated_by_tool is None
    assert f2.confidence_score == 0.8
    assert f2.severity == Severity.LOW


def test_finding_correlator_file_level_finding_matches_any_alert_in_file() -> None:
    """File-level findings (line_start=0, line_end=0) match alerts belonging to the same file."""
    correlator = FindingCorrelator()

    findings = [
        FindingDraft(
            category=FindingCategory.CORRECTNESS,
            severity=Severity.LOW,
            file_path="src/calculator.py",
            line_start=0,
            line_end=0,
            title="File Level Issue",
            description="General architecture issue in file.",
        )
    ]

    alerts = [
        StaticAnalysisAlert(
            tool="ruff",
            rule_code="F821",
            file_path="src/calculator.py",
            line_number=42,
            message="Undefined name 'missing_var'",
            severity=Severity.HIGH,
        )
    ]

    correlated, matched = correlator.correlate(findings, alerts)
    assert len(matched) == 1
    assert correlated[0].corroborated_by_tool == "ruff"
    assert correlated[0].confidence_score == 1.0
    assert correlated[0].severity == Severity.HIGH
