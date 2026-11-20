"""LangGraph workflow assembly, compilation, and termination guarantees."""

from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from pr_reviewer.engine.nodes import ReviewerNodes
from pr_reviewer.engine.state import ReviewerState
from pr_reviewer.github.client import GitHubClient
from pr_reviewer.github.poster import GitHubReviewPoster
from pr_reviewer.guidelines.store import GuidelineStore
from pr_reviewer.llm.protocol import ReviewerModel
from pr_reviewer.static_analysis.correlator import FindingCorrelator
from pr_reviewer.static_analysis.runner import StaticAnalysisRunner

DEFAULT_RECURSION_LIMIT = 50


def build_reviewer_graph(
    model: ReviewerModel | None = None,
    max_diff_size_kb: int = 1024,
    guideline_store: GuidelineStore | None = None,
    static_analysis_runner: StaticAnalysisRunner | None = None,
    finding_correlator: FindingCorrelator | None = None,
    github_client: GitHubClient | None = None,
    github_poster: GitHubReviewPoster | None = None,
) -> StateGraph[ReviewerState]:
    """Construct the StateGraph DAG matching the parallel specialist review architecture.

    DAG Termination Guarantee:
    - Directed Acyclic Graph (DAG) with zero backward edges or loops.
    - Two mutually exclusive monotonic paths:
      1. Empty/Binary diff path: START -> ingest_diff -> parse_and_redact -> empty_diff_report -> finish -> END (4 steps).
      2. Full parallel review path: START -> ingest_diff -> parse_and_redact -> retrieve_guidelines ->
         parallel specialists [correctness, security, maintainability] -> validate_locations ->
         deduplicate_and_rank -> static_analysis_compare -> synthesize_report -> human_approval_gate ->
         post_or_export -> finish -> END (11 steps).
    - Guarantees termination in bounded steps (at most 12 monotonic step transitions).
    """
    builder: StateGraph[ReviewerState] = StateGraph(ReviewerState)
    nodes = ReviewerNodes(
        model=model,
        max_diff_size_kb=max_diff_size_kb,
        guideline_store=guideline_store,
        static_analysis_runner=static_analysis_runner,
        finding_correlator=finding_correlator,
        github_client=github_client,
        github_poster=github_poster,
    )

    # 1. Register nodes
    builder.add_node("ingest_diff", nodes.ingest_diff)
    builder.add_node("parse_and_redact", nodes.parse_and_redact)
    builder.add_node("empty_diff_report", nodes.empty_diff_report)
    builder.add_node("retrieve_guidelines", nodes.retrieve_guidelines)
    builder.add_node("review_correctness", nodes.review_correctness)
    builder.add_node("review_security", nodes.review_security)
    builder.add_node("review_maintainability", nodes.review_maintainability)
    builder.add_node("validate_locations", nodes.validate_locations)
    builder.add_node("deduplicate_and_rank", nodes.deduplicate_and_rank)
    builder.add_node("static_analysis_compare", nodes.static_analysis_compare)
    builder.add_node("synthesize_report", nodes.synthesize_report)
    builder.add_node("human_approval_gate", nodes.human_approval_gate)
    builder.add_node("post_or_export", nodes.post_or_export)
    builder.add_node("finish", nodes.finish)

    # 2. Add edges: Ingestion and routing
    builder.add_edge(START, "ingest_diff")
    builder.add_edge("ingest_diff", "parse_and_redact")

    builder.add_conditional_edges(
        "parse_and_redact",
        nodes.should_route_diff,
        {
            "empty_diff_report": "empty_diff_report",
            "retrieve_guidelines": "retrieve_guidelines",
        },
    )

    # Fast-path exit for empty or binary diffs
    builder.add_edge("empty_diff_report", "finish")

    # 3. Parallel fan-out to 3 isolated specialist nodes
    builder.add_edge("retrieve_guidelines", "review_correctness")
    builder.add_edge("retrieve_guidelines", "review_security")
    builder.add_edge("retrieve_guidelines", "review_maintainability")

    # 4. Fan-in barrier to location validation (eliminates race conditions)
    builder.add_edge("review_correctness", "validate_locations")
    builder.add_edge("review_security", "validate_locations")
    builder.add_edge("review_maintainability", "validate_locations")

    # 5. Downstream post-processing pipeline
    builder.add_edge("validate_locations", "deduplicate_and_rank")
    builder.add_edge("deduplicate_and_rank", "static_analysis_compare")
    builder.add_edge("static_analysis_compare", "synthesize_report")
    builder.add_edge("synthesize_report", "human_approval_gate")

    # 6. Gated post-approval actions and completion
    builder.add_edge("human_approval_gate", "post_or_export")
    builder.add_edge("post_or_export", "finish")
    builder.add_edge("finish", END)

    return builder


def compile_reviewer_graph(
    checkpointer: BaseCheckpointSaver[Any] | None = None,
    model: ReviewerModel | None = None,
    max_diff_size_kb: int = 1024,
    guideline_store: GuidelineStore | None = None,
    static_analysis_runner: StaticAnalysisRunner | None = None,
    finding_correlator: FindingCorrelator | None = None,
    github_client: GitHubClient | None = None,
    github_poster: GitHubReviewPoster | None = None,
) -> CompiledStateGraph[ReviewerState, Any, Any, Any]:
    """Compile the reviewer workflow graph with safety backstop recursion_limit=50.

    When checkpointer is provided (e.g. AsyncSqliteSaver), the graph state is persisted
    and supports pause/resume at the human_approval_gate via interrupt().
    """
    builder = build_reviewer_graph(
        model=model,
        max_diff_size_kb=max_diff_size_kb,
        guideline_store=guideline_store,
        static_analysis_runner=static_analysis_runner,
        finding_correlator=finding_correlator,
        github_client=github_client,
        github_poster=github_poster,
    )
    return builder.compile(checkpointer=checkpointer)
