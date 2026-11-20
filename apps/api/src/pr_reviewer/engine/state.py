"""State schema for the LangGraph parallel code review workflow."""

from typing import Any, Literal, TypedDict


class ReviewerState(TypedDict, total=False):
    """Complete, strictly JSON-serializable state dictionary for LangGraph code review engine.

    Designed to support seamless AsyncSqliteSaver checkpointing and concurrent parallel
    specialist execution without state-update race conditions.
    """

    # Input keys
    review_id: str
    repo_path_or_url: str
    source_type: Literal["local_diff", "git_range", "github_pr"]
    raw_diff: str
    parsed_files: list[dict[str, Any]]  # Serialized list of FileDiff dicts
    guidelines: list[dict[str, Any]]  # Guideline passages / standards
    static_analysis_alerts: list[dict[str, Any]]  # Linter alerts from Ruff / Bandit

    # Specialist output keys (strictly isolated keys to prevent race conditions during fan-out)
    correctness_findings: list[dict[str, Any]]
    security_findings: list[dict[str, Any]]
    maintainability_findings: list[dict[str, Any]]

    # Post-processed keys
    validated_findings: list[
        dict[str, Any]
    ]  # Findings validated against modified intervals
    deduplicated_findings: list[
        dict[str, Any]
    ]  # Deduplicated and severity-ranked findings
    review_summary: dict[str, Any]  # Executive review summary dictionary

    # Gate & control keys
    approval_status: Literal["pending", "approved", "rejected", "modified"]
    approved_actions: list[str]  # e.g. ["export_markdown", "post_github"]
    external_action_results: list[
        dict[str, Any]
    ]  # Results of executing approved side effects
    modified_summary: dict[str, Any] | None

    error: dict[str, str] | None  # Standardized error dictionary if failed
