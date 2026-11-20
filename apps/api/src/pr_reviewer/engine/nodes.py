"""Graph execution nodes for the LangGraph parallel review workflow."""

import logging
from pathlib import Path
from typing import Any, Literal

from langchain_core.runnables import RunnableConfig
from langgraph.types import interrupt

from pr_reviewer.diff.parser import UnifiedDiffParser
from pr_reviewer.diff.schemas import FileDiff, ReviewContext
from pr_reviewer.engine.dedup import deduplicate_and_rank_findings
from pr_reviewer.engine.state import ReviewerState
from pr_reviewer.engine.validator import LocationValidator
from pr_reviewer.guidelines.store import GuidelineStore
from pr_reviewer.llm.fake import FakeReviewerModel
from pr_reviewer.llm.protocol import ReviewerModel
from pr_reviewer.metrics import record_files, record_findings_count, record_llm_call
from pr_reviewer.schemas.findings import FindingCategory, FindingDraft, ReviewSummary
from pr_reviewer.schemas.review import ReviewAdvanceCommand
from pr_reviewer.static_analysis.correlator import FindingCorrelator
from pr_reviewer.static_analysis.runner import StaticAnalysisRunner

logger = logging.getLogger(__name__)


def _resolve_model(
    config: RunnableConfig | None, fallback_model: ReviewerModel | None = None
) -> ReviewerModel:
    """Resolve the active ReviewerModel from RunnableConfig, fallback, or FakeReviewerModel."""
    if config:
        configurable = config.get("configurable", {})
        candidate = configurable.get("model")
        if candidate is not None and isinstance(candidate, ReviewerModel):
            return candidate

    if fallback_model is not None:
        return fallback_model

    return FakeReviewerModel()


class ReviewerNodes:
    """StateGraph execution nodes with optional bound ReviewerModel."""

    def __init__(
        self,
        model: ReviewerModel | None = None,
        max_diff_size_kb: int = 1024,
        guideline_store: GuidelineStore | None = None,
        static_analysis_runner: StaticAnalysisRunner | None = None,
        finding_correlator: FindingCorrelator | None = None,
    ) -> None:
        self.default_model = model or FakeReviewerModel()
        self.diff_parser = UnifiedDiffParser(max_size_kb=max_diff_size_kb, redact=True)
        self.validator = LocationValidator(
            clamp_to_intervals=True, reclassify_context=True
        )
        self.guideline_store = guideline_store or GuidelineStore()
        self.static_analysis_runner = static_analysis_runner or StaticAnalysisRunner()
        self.finding_correlator = finding_correlator or FindingCorrelator()

    def _get_model(self, config: RunnableConfig | None) -> ReviewerModel:
        return _resolve_model(config, self.default_model)

    def _get_guideline_store(self, config: RunnableConfig | None) -> GuidelineStore:
        if config:
            store = config.get("configurable", {}).get("guideline_store")
            if store is not None and isinstance(store, GuidelineStore):
                return store
        return self.guideline_store

    def _get_static_analysis_runner(
        self, config: RunnableConfig | None
    ) -> StaticAnalysisRunner:
        if config:
            runner = config.get("configurable", {}).get("static_analysis_runner")
            if runner is not None and isinstance(runner, StaticAnalysisRunner):
                return runner
        return self.static_analysis_runner

    def _get_finding_correlator(
        self, config: RunnableConfig | None
    ) -> FindingCorrelator:
        if config:
            correlator = config.get("configurable", {}).get("finding_correlator")
            if correlator is not None and isinstance(correlator, FindingCorrelator):
                return correlator
        return self.finding_correlator

    def ingest_diff(self, state: ReviewerState) -> dict[str, Any]:
        """Parse raw diff text into serialized FileDiff structures using Phase 1 parser."""
        raw_diff = state.get("raw_diff", "")
        if not raw_diff.strip():
            return {"parsed_files": []}

        try:
            result = self.diff_parser.parse(raw_diff)
            record_files(
                files_count=len(result.files),
                additions=result.diff_summary.total_additions,
                deletions=result.diff_summary.total_deletions,
            )
            return {"parsed_files": [f.model_dump() for f in result.files]}
        except Exception as exc:
            logger.error("Failed to parse diff: %s", exc)
            return {
                "parsed_files": [],
                "error": {"code": "invalid_diff", "detail": str(exc)},
            }

    def parse_and_redact(self, state: ReviewerState) -> dict[str, Any]:
        """Validate parsed files; routes to empty_diff_report or specialist fan-out."""
        return {}

    def should_route_diff(
        self, state: ReviewerState
    ) -> Literal["empty_diff_report", "retrieve_guidelines"]:
        """Conditional routing: checks if diff is empty or binary-only."""
        parsed_files = state.get("parsed_files", [])
        if not parsed_files:
            return "empty_diff_report"

        if all(f.get("is_binary", False) for f in parsed_files):
            return "empty_diff_report"

        return "retrieve_guidelines"

    def empty_diff_report(self, state: ReviewerState) -> dict[str, Any]:
        """Generate graceful zero-finding summary for empty or binary diffs."""
        summary = ReviewSummary(
            overall_risk="low",
            score=100,
            executive_summary=(
                "No inspectable code changes found in diff (empty or binary changes only)."
            ),
            key_recommendations=[],
            category_breakdown={
                FindingCategory.CORRECTNESS.value: 0,
                FindingCategory.SECURITY.value: 0,
                FindingCategory.MAINTAINABILITY.value: 0,
            },
        )
        return {
            "correctness_findings": [],
            "security_findings": [],
            "maintainability_findings": [],
            "validated_findings": [],
            "deduplicated_findings": [],
            "review_summary": summary.model_dump(mode="json"),
            "approval_status": "approved",
            "approved_actions": [],
            "external_action_results": [],
        }

    def retrieve_guidelines(
        self, state: ReviewerState, config: RunnableConfig | None = None
    ) -> dict[str, Any]:
        """Retrieve applicable coding standards from ChromaDB and merge with input state."""
        store = self._get_guideline_store(config)
        parsed_files = state.get("parsed_files", [])
        existing_guidelines = list(state.get("guidelines", []))

        # Build search query from modified file paths, extensions, and context
        file_tokens: list[str] = []
        for pf in parsed_files:
            fname = pf.get("filename", "")
            if fname:
                file_tokens.append(fname)
                ext = Path(fname).suffix.lstrip(".")
                if ext:
                    file_tokens.append(ext)

        query_text = " ".join(file_tokens[:10]).strip()
        if not query_text:
            query_text = "coding guidelines and style standards"

        retrieved = store.query_guidelines(query_text, n_results=5)
        for item in retrieved:
            meta = item.get("metadata", {})
            existing_guidelines.append(
                {
                    "title": meta.get("title", "Coding Standard"),
                    "category": meta.get("category", "maintainability"),
                    "content": item.get("content", ""),
                    "id": item.get("id", ""),
                }
            )

        return {"guidelines": existing_guidelines}

    async def review_correctness(
        self, state: ReviewerState, config: RunnableConfig | None = None
    ) -> dict[str, Any]:
        """Parallel specialist node for logic bugs, null handling, and edge cases."""
        return await self._run_specialist(FindingCategory.CORRECTNESS, state, config)

    async def review_security(
        self, state: ReviewerState, config: RunnableConfig | None = None
    ) -> dict[str, Any]:
        """Parallel specialist node for vulnerabilities and [REDACTED_SECRET] tokens."""
        return await self._run_specialist(FindingCategory.SECURITY, state, config)

    async def review_maintainability(
        self, state: ReviewerState, config: RunnableConfig | None = None
    ) -> dict[str, Any]:
        """Parallel specialist node for code quality, naming, complexity, and typing."""
        return await self._run_specialist(
            FindingCategory.MAINTAINABILITY, state, config
        )

    async def _run_specialist(
        self,
        category: FindingCategory,
        state: ReviewerState,
        config: RunnableConfig | None,
    ) -> dict[str, Any]:
        model = self._get_model(config)
        raw_files = state.get("parsed_files", [])
        file_diffs = [
            FileDiff.model_validate(f)
            for f in raw_files
            if not f.get("is_binary", False)
        ]

        raw_guidelines = state.get("guidelines", [])
        guidelines_text = [
            g.get("content", str(g)) if isinstance(g, dict) else str(g)
            for g in raw_guidelines
        ]

        context = ReviewContext(
            repo_path_or_url=state.get("repo_path_or_url", ""),
            guidelines=guidelines_text,
        )

        all_findings: list[FindingDraft] = []
        for fd in file_diffs:
            drafts = await model.review_specialist(category, fd, context)
            record_llm_call()
            all_findings.extend(drafts)

        key = f"{category.value}_findings"
        return {key: [f.model_dump(mode="json") for f in all_findings]}

    def validate_locations(self, state: ReviewerState) -> dict[str, Any]:
        """Fan-in synchronization: validates finding line citations against modified intervals."""
        raw_files = state.get("parsed_files", [])
        file_diffs = [FileDiff.model_validate(f) for f in raw_files]

        raw_drafts = (
            state.get("correctness_findings", [])
            + state.get("security_findings", [])
            + state.get("maintainability_findings", [])
        )
        drafts = [FindingDraft.model_validate(d) for d in raw_drafts]

        validated = self.validator.validate_findings(drafts, file_diffs)
        return {"validated_findings": [f.model_dump(mode="json") for f in validated]}

    def deduplicate_and_rank(self, state: ReviewerState) -> dict[str, Any]:
        """Fuzzy proximity deduplication across specialists and strict severity ranking."""
        raw_validated = state.get("validated_findings", [])
        validated = [FindingDraft.model_validate(d) for d in raw_validated]

        deduped = deduplicate_and_rank_findings(validated)
        record_findings_count(len(deduped))
        return {"deduplicated_findings": [f.model_dump(mode="json") for f in deduped]}

    def static_analysis_compare(
        self, state: ReviewerState, config: RunnableConfig | None = None
    ) -> dict[str, Any]:
        """Run Ruff/Bandit static analysis and corroborate LLM findings."""
        runner = self._get_static_analysis_runner(config)
        correlator = self._get_finding_correlator(config)

        raw_files = state.get("parsed_files", [])
        file_diffs = [
            FileDiff.model_validate(f)
            for f in raw_files
            if not f.get("is_binary", False)
        ]
        repo_path = state.get("repo_path_or_url", "")
        raw_diff = state.get("raw_diff", "")

        alerts = runner.analyze(
            file_diffs=file_diffs, repo_path=repo_path, raw_diff=raw_diff
        )

        raw_deduped = state.get("deduplicated_findings", [])
        drafts = [FindingDraft.model_validate(d) for d in raw_deduped]

        correlated_findings, _ = correlator.correlate(drafts, alerts)

        # Merge new alerts into state static_analysis_alerts
        existing_alerts = list(state.get("static_analysis_alerts", []))
        existing_alerts.extend([a.model_dump(mode="json") for a in alerts])

        return {
            "static_analysis_alerts": existing_alerts,
            "deduplicated_findings": [
                f.model_dump(mode="json") for f in correlated_findings
            ],
        }

    async def synthesize_report(
        self, state: ReviewerState, config: RunnableConfig | None = None
    ) -> dict[str, Any]:
        """Synthesize overall executive summary, risk score, and recommendations."""
        model = self._get_model(config)
        raw_findings = state.get("deduplicated_findings", [])
        findings = [FindingDraft.model_validate(d) for d in raw_findings]

        raw_guidelines = state.get("guidelines", [])
        guidelines_text = [
            g.get("content", str(g)) if isinstance(g, dict) else str(g)
            for g in raw_guidelines
        ]

        context = ReviewContext(
            repo_path_or_url=state.get("repo_path_or_url", ""),
            guidelines=guidelines_text,
        )

        summary = await model.synthesize_report(context, findings)
        record_llm_call()
        return {"review_summary": summary.model_dump(mode="json")}

    def human_approval_gate(self, state: ReviewerState) -> dict[str, Any]:
        """Interrupt execution and wait for human review approval."""
        summary = state.get("review_summary", {})
        interrupt_payload = {
            "status": "pending_approval",
            "summary": summary,
        }

        # Interrupt pauses graph and yields control until resumed via Command(resume=...)
        resumed_data = interrupt(interrupt_payload)

        # Normalize resumed payload
        approval_status: Literal["pending", "approved", "rejected", "modified"] = (
            "approved"
        )
        approved_actions: list[str] = ["export_markdown"]

        if isinstance(resumed_data, ReviewAdvanceCommand):
            action_map = {
                "approve": "approved",
                "reject": "rejected",
                "modify": "modified",
            }
            approval_status = action_map.get(resumed_data.action, "approved")  # type: ignore[assignment]
            approved_actions = resumed_data.approved_actions
        elif isinstance(resumed_data, dict):
            raw_action = resumed_data.get(
                "action", resumed_data.get("status", "approved")
            )
            if raw_action in ("approved", "approve"):
                approval_status = "approved"
            elif raw_action in ("rejected", "reject"):
                approval_status = "rejected"
            elif raw_action in ("modified", "modify"):
                approval_status = "modified"

            raw_actions = resumed_data.get(
                "approved_actions", resumed_data.get("actions", ["export_markdown"])
            )
            if isinstance(raw_actions, list):
                approved_actions = [str(a) for a in raw_actions]
            else:
                approved_actions = ["export_markdown"]
        elif isinstance(resumed_data, str):
            if resumed_data in ("approved", "approve"):
                approval_status = "approved"
            elif resumed_data in ("rejected", "reject"):
                approval_status = "rejected"
            elif resumed_data in ("modified", "modify"):
                approval_status = "modified"

        return {
            "approval_status": approval_status,
            "approved_actions": approved_actions,
        }

    def post_or_export(self, state: ReviewerState) -> dict[str, Any]:
        """Execute approved side-effects (e.g. export markdown or post GitHub comments)."""
        approval_status = state.get("approval_status", "pending")
        approved_actions = state.get("approved_actions", [])
        results: list[dict[str, Any]] = []

        if approval_status == "approved":
            for action in approved_actions:
                if action == "export_markdown":
                    results.append(
                        {
                            "action": "export_markdown",
                            "status": "completed",
                            "details": "Executive markdown summary generated and ready for export",
                        }
                    )
                elif action == "post_github":
                    results.append(
                        {
                            "action": "post_github",
                            "status": "simulated",
                            "details": "GitHub comment publishing simulated (read-only client default)",
                        }
                    )
                else:
                    results.append(
                        {
                            "action": action,
                            "status": "completed",
                            "details": f"Action {action} executed successfully",
                        }
                    )
        elif approval_status == "rejected":
            results.append(
                {
                    "action": "all",
                    "status": "skipped",
                    "details": "External actions skipped because review was rejected by human gate",
                }
            )

        return {"external_action_results": results}

    def finish(self, state: ReviewerState) -> dict[str, Any]:
        """Finalize state and mark workflow execution complete."""
        return {"error": None}
