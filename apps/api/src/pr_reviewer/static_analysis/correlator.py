"""Finding cross-correlation engine linking static analysis alerts to LLM review findings."""

from pathlib import Path

from pr_reviewer.schemas.findings import FindingCategory, FindingDraft
from pr_reviewer.static_analysis.runner import StaticAnalysisAlert


class FindingCorrelator:
    """Matches linter and scanner alerts against LLM findings to corroborate defects."""

    def __init__(self, proximity_tolerance_lines: int = 2) -> None:
        self.proximity_tolerance = proximity_tolerance_lines

    def correlate(
        self,
        findings: list[FindingDraft],
        alerts: list[StaticAnalysisAlert],
    ) -> tuple[list[FindingDraft], list[StaticAnalysisAlert]]:
        """Correlate static analysis alerts with findings.

        Updates finding.corroborated_by_tool, boosts confidence_score to 1.0,
        promotes severity if the tool detected higher severity, and adds corroboration note.
        """
        if not findings or not alerts:
            return findings, []

        correlated_findings: list[FindingDraft] = []
        matched_alerts: list[StaticAnalysisAlert] = []

        for f in findings:
            finding_copy = f.model_copy()
            norm_finding_file = self._normalize_path(finding_copy.file_path)

            tools_matched: list[str] = []
            if finding_copy.corroborated_by_tool:
                tools_matched.append(finding_copy.corroborated_by_tool)

            highest_alert_sev = finding_copy.severity
            corroboration_notes: list[str] = []

            for alert in alerts:
                norm_alert_file = self._normalize_path(alert.file_path)
                if norm_finding_file != norm_alert_file:
                    continue

                if not self._is_line_match(
                    alert.line_number, finding_copy.line_start, finding_copy.line_end
                ):
                    continue

                if not self._is_category_compatible(finding_copy.category, alert):
                    continue

                matched_alerts.append(alert)
                if alert.tool not in tools_matched:
                    tools_matched.append(alert.tool)

                if alert.severity > highest_alert_sev:
                    highest_alert_sev = alert.severity

                corroboration_notes.append(
                    f"{alert.tool.capitalize()} {alert.rule_code}: {alert.message}"
                )

            if tools_matched:
                finding_copy.corroborated_by_tool = ", ".join(tools_matched)
                finding_copy.confidence_score = 1.0
                finding_copy.severity = highest_alert_sev

                # Append concise corroboration metadata if not already noted
                corrob_tag = f"[Corroborated by {finding_copy.corroborated_by_tool}]"
                if corrob_tag not in finding_copy.description:
                    detail_str = "; ".join(corroboration_notes[:2])
                    finding_copy.description = (
                        f"{finding_copy.description}\n\n{corrob_tag} {detail_str}"
                    )

            correlated_findings.append(finding_copy)

        return correlated_findings, matched_alerts

    def _is_line_match(self, alert_line: int, start: int, end: int) -> bool:
        """Check if alert line matches finding coordinates within proximity tolerance."""
        if start == 0 and end == 0:
            # File-level finding matches any alert in the file
            return True

        min_bound = max(1, start - self.proximity_tolerance)
        max_bound = end + self.proximity_tolerance
        return min_bound <= alert_line <= max_bound

    def _is_category_compatible(
        self, category: FindingCategory, alert: StaticAnalysisAlert
    ) -> bool:
        """Verify whether tool alert logically corresponds to finding category."""
        if alert.tool == "bandit":
            return category == FindingCategory.SECURITY

        if alert.tool == "ruff":
            code = alert.rule_code.upper()
            if code.startswith("S"):
                return category == FindingCategory.SECURITY
            if code.startswith("E") or code.startswith("F"):
                return category in (
                    FindingCategory.CORRECTNESS,
                    FindingCategory.MAINTAINABILITY,
                )
            return True

        return True

    def _normalize_path(self, path_str: str) -> str:
        """Normalize path string for reliable equality check."""
        p = Path(path_str)
        return str(p).lstrip("./").strip()
