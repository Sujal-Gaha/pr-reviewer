"""Deterministic Fake Reviewer Model for offline, zero-dependency testing."""

import asyncio
from collections import Counter

from pr_reviewer.diff.redactor import REDACTION_MARKER
from pr_reviewer.diff.schemas import FileDiff, ReviewContext
from pr_reviewer.errors import LLMOutputError, LLMUnavailableError
from pr_reviewer.schemas.findings import (
    FindingCategory,
    FindingDraft,
    OverallRisk,
    ReviewSummary,
    Severity,
)


class FakeReviewerModel:
    """100% deterministic, offline test implementation of ReviewerModel protocol."""

    def __init__(
        self,
        canned_findings: list[FindingDraft] | None = None,
        canned_summary: ReviewSummary | None = None,
        findings_by_category: dict[FindingCategory | str, list[FindingDraft]] | None = None,
        should_fail_output: bool = False,
        should_timeout: bool = False,
        delay_seconds: float = 0.0,
    ) -> None:
        self.canned_findings = canned_findings
        self.canned_summary = canned_summary
        self.findings_by_category = findings_by_category or {}
        self.should_fail_output = should_fail_output
        self.should_timeout = should_timeout
        self.delay_seconds = delay_seconds

        # Observability / tracking for assertions in tests
        self.call_count: int = 0
        self.specialist_calls: list[tuple[FindingCategory, str]] = []
        self.synthesis_calls: int = 0

    async def review_specialist(
        self,
        category: FindingCategory,
        file_diff: FileDiff,
        context: ReviewContext,
    ) -> list[FindingDraft]:
        """Perform targeted review on a single changed file deterministically."""
        self.call_count += 1
        self.specialist_calls.append((category, file_diff.filename))

        if self.delay_seconds > 0:
            await asyncio.sleep(self.delay_seconds)

        if self.should_timeout:
            raise LLMUnavailableError("Simulated LLM call timed out")

        if self.should_fail_output:
            raise LLMOutputError("Simulated invalid LLM output")

        # Explicit canned responses override
        if self.canned_findings is not None:
            return list(self.canned_findings)

        cat_key = category.value if isinstance(category, FindingCategory) else str(category)
        if cat_key in self.findings_by_category:
            return list(self.findings_by_category[cat_key])
        if category in self.findings_by_category:
            return list(self.findings_by_category[category])

        # Built-in deterministic simulation logic
        findings: list[FindingDraft] = []

        # 1. Security check for [REDACTED_SECRET] (Critical Requirement)
        if category == FindingCategory.SECURITY:
            findings.extend(self._detect_redacted_secrets(file_diff))

        # 2. Deterministic patterns in added lines
        findings.extend(self._detect_deterministic_patterns(category, file_diff))

        return findings

    async def synthesize_report(
        self,
        review_context: ReviewContext,
        findings: list[FindingDraft],
    ) -> ReviewSummary:
        """Synthesize overall executive summary, score, and key recommendations."""
        self.call_count += 1
        self.synthesis_calls += 1

        if self.delay_seconds > 0:
            await asyncio.sleep(self.delay_seconds)

        if self.should_timeout:
            raise LLMUnavailableError("Simulated LLM synthesis timed out")

        if self.should_fail_output:
            raise LLMOutputError("Simulated invalid LLM synthesis output")

        if self.canned_summary is not None:
            return self.canned_summary

        return self._compute_deterministic_summary(findings, review_context)

    def _detect_redacted_secrets(self, file_diff: FileDiff) -> list[FindingDraft]:
        """Detect lines containing [REDACTED_SECRET] and emit critical security findings."""
        findings: list[FindingDraft] = []

        for hunk in file_diff.hunks:
            current_new_line = hunk.new_start
            for line in hunk.lines:
                if line.startswith("-"):
                    continue
                if line.startswith("+"):
                    if REDACTION_MARKER in line:
                        clean_snippet = line.lstrip("+").strip()
                        findings.append(
                            FindingDraft(
                                category=FindingCategory.SECURITY,
                                severity=Severity.CRITICAL,
                                file_path=file_diff.filename,
                                line_start=current_new_line,
                                line_end=current_new_line,
                                title="Hardcoded Secret Detected",
                                description=(
                                    "A confirmed hardcoded credential was detected and masked prior to "
                                    "transmission. Hardcoded credentials present a severe security risk."
                                ),
                                suggestion=(
                                    "Extract credentials into environment variables, configuration files, "
                                    "or a cloud secrets manager."
                                ),
                                code_snippet=clean_snippet,
                            )
                        )
                    current_new_line += 1
                elif not line.startswith("\\"):
                    current_new_line += 1

        return findings

    def _detect_deterministic_patterns(
        self,
        category: FindingCategory,
        file_diff: FileDiff,
    ) -> list[FindingDraft]:
        """Detect simple patterns in diff lines for deterministic test fixtures."""
        findings: list[FindingDraft] = []

        for hunk in file_diff.hunks:
            current_new_line = hunk.new_start
            for line in hunk.lines:
                if line.startswith("-"):
                    continue
                if line.startswith("+"):
                    clean = line.lstrip("+").strip()

                    # Correctness patterns
                    if category == FindingCategory.CORRECTNESS:
                        if "except Exception:" in clean or "except:" in clean:
                            findings.append(
                                FindingDraft(
                                    category=FindingCategory.CORRECTNESS,
                                    severity=Severity.HIGH,
                                    file_path=file_diff.filename,
                                    line_start=current_new_line,
                                    line_end=current_new_line,
                                    title="Broad Exception Handling",
                                    description="Catching broad Exception can mask critical bugs.",
                                    suggestion="Catch specific exception types.",
                                    code_snippet=clean,
                                )
                            )
                        elif "range(len(" in clean and "+ 1" in clean:
                            findings.append(
                                FindingDraft(
                                    category=FindingCategory.CORRECTNESS,
                                    severity=Severity.HIGH,
                                    file_path=file_diff.filename,
                                    line_start=current_new_line,
                                    line_end=current_new_line,
                                    title="Off-By-One Index Boundary Error",
                                    description="Loop range exceeds sequence length by 1, leading to IndexError at runtime.",
                                    suggestion="Use range(len(items)) or iterate over items directly.",
                                    code_snippet=clean,
                                )
                            )
                        elif "open(" in clean and not clean.startswith("with "):
                            findings.append(
                                FindingDraft(
                                    category=FindingCategory.CORRECTNESS,
                                    severity=Severity.MEDIUM,
                                    file_path=file_diff.filename,
                                    line_start=current_new_line,
                                    line_end=current_new_line,
                                    title="Unclosed File Resource Leak",
                                    description="File opened without context manager or guaranteed close on exception.",
                                    suggestion="Use 'with open(...) as f:' context manager.",
                                    code_snippet=clean,
                                )
                            )

                    # Security patterns
                    elif category == FindingCategory.SECURITY:
                        if "subprocess.check_output" in clean and "shell=True" in clean:
                            findings.append(
                                FindingDraft(
                                    category=FindingCategory.SECURITY,
                                    severity=Severity.HIGH,
                                    file_path=file_diff.filename,
                                    line_start=current_new_line,
                                    line_end=current_new_line,
                                    title="Command Injection Vulnerability",
                                    description="Unsanitized shell execution with user input poses severe command injection risk.",
                                    suggestion="Pass arguments as a sequence without shell=True.",
                                    code_snippet=clean,
                                )
                            )
                        elif "cursor.execute(query)" in clean or (
                            "SELECT " in clean and "WHERE " in clean and "{" in clean
                        ):
                            findings.append(
                                FindingDraft(
                                    category=FindingCategory.SECURITY,
                                    severity=Severity.HIGH,
                                    file_path=file_diff.filename,
                                    line_start=current_new_line,
                                    line_end=current_new_line,
                                    title="SQL Injection Vulnerability",
                                    description="Dynamic SQL query construction allows arbitrary SQL injection.",
                                    suggestion="Use parameterized queries.",
                                    code_snippet=clean,
                                )
                            )
                        elif "os.path.join" in clean and ("log_filename" in clean or "/var/log" in clean):
                            findings.append(
                                FindingDraft(
                                    category=FindingCategory.SECURITY,
                                    severity=Severity.MEDIUM,
                                    file_path=file_diff.filename,
                                    line_start=current_new_line,
                                    line_end=current_new_line,
                                    title="Path Traversal Vulnerability",
                                    description="Unsanitized path concatenation allows directory traversal.",
                                    suggestion="Validate and resolve path against safe base directory.",
                                    code_snippet=clean,
                                )
                            )

                    # Maintainability patterns
                    elif category == FindingCategory.MAINTAINABILITY:
                        if "TODO" in clean or "FIXME" in clean:
                            findings.append(
                                FindingDraft(
                                    category=FindingCategory.MAINTAINABILITY,
                                    severity=Severity.LOW,
                                    file_path=file_diff.filename,
                                    line_start=current_new_line,
                                    line_end=current_new_line,
                                    title="Unresolved TODO or FIXME",
                                    description="Found pending TODO/FIXME marker in committed code.",
                                    suggestion="Resolve or file a ticket before merging.",
                                    code_snippet=clean,
                                )
                            )
                        elif "order_calculator" in file_diff.filename and (
                            "discount" in clean and "> 0.5" in clean
                        ):
                            findings.append(
                                FindingDraft(
                                    category=FindingCategory.MAINTAINABILITY,
                                    severity=Severity.LOW,
                                    file_path=file_diff.filename,
                                    line_start=current_new_line,
                                    line_end=current_new_line + 6,
                                    title="Duplicate Logic and High Cyclomatic Complexity",
                                    description="Duplicated discount calculation branches and deep control nesting degrade maintainability.",
                                    suggestion="Refactor duplicated logic into a shared expression and use descriptive variable names.",
                                    code_snippet=clean,
                                )
                            )

                    current_new_line += 1
                elif not line.startswith("\\"):
                    current_new_line += 1

        return findings

    def _compute_deterministic_summary(
        self,
        findings: list[FindingDraft],
        context: ReviewContext,
    ) -> ReviewSummary:
        """Compute summary score and risk from findings list."""
        breakdown_counter = Counter(
            f.category.value if isinstance(f.category, FindingCategory) else str(f.category) for f in findings
        )
        category_breakdown = {
            FindingCategory.CORRECTNESS.value: breakdown_counter.get(FindingCategory.CORRECTNESS.value, 0),
            FindingCategory.SECURITY.value: breakdown_counter.get(FindingCategory.SECURITY.value, 0),
            FindingCategory.MAINTAINABILITY.value: breakdown_counter.get(
                FindingCategory.MAINTAINABILITY.value, 0
            ),
        }

        # Calculate score and risk based on severities
        score = 100
        severities = [f.severity for f in findings]

        for sev in severities:
            if sev == Severity.CRITICAL:
                score -= 30
            elif sev == Severity.HIGH:
                score -= 15
            elif sev == Severity.MEDIUM:
                score -= 7
            elif sev == Severity.LOW:
                score -= 2

        score = max(0, min(100, score))

        overall_risk: OverallRisk = "low"
        if any(s == Severity.CRITICAL for s in severities):
            overall_risk = "critical"
        elif any(s == Severity.HIGH for s in severities):
            overall_risk = "high"
        elif any(s == Severity.MEDIUM for s in severities):
            overall_risk = "medium"

        # Build recommendations
        recommendations: list[str] = []
        for f in findings:
            if f.severity in (Severity.CRITICAL, Severity.HIGH):
                recommendations.append(f"{f.title}: {f.suggestion or f.description}")
        if not recommendations and findings:
            recommendations.append(
                f"{findings[0].title}: {findings[0].suggestion or findings[0].description}"
            )
        if not recommendations:
            recommendations.append("Code changes look clean and well-structured.")

        summary_title = context.pr_title or "Code changes"
        exec_summary = (
            f"Review completed for '{summary_title}' with {len(findings)} total finding(s). "
            f"Risk assessment evaluated as {overall_risk.upper()} (score: {score}/100)."
        )

        return ReviewSummary(
            overall_risk=overall_risk,
            score=score,
            executive_summary=exec_summary,
            key_recommendations=recommendations[:5],
            category_breakdown=category_breakdown,
        )
