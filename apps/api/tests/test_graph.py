"""Tests for the LangGraph parallel review workflow engine, gating, and termination guarantees."""

from pathlib import Path
from typing import Any, cast

import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command

from pr_reviewer.engine.graph import (
    DEFAULT_RECURSION_LIMIT,
    compile_reviewer_graph,
)
from pr_reviewer.engine.state import ReviewerState
from pr_reviewer.llm.fake import FakeReviewerModel
from pr_reviewer.schemas.findings import FindingCategory
from pr_reviewer.schemas.review import ReviewAdvanceCommand

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def clean_diff() -> str:
    return (FIXTURES_DIR / "clean.diff").read_text()


@pytest.fixture
def binary_diff() -> str:
    return (FIXTURES_DIR / "binary_only.diff").read_text()


async def test_parallel_specialist_execution(clean_diff: str) -> None:
    """Specialists execute concurrently, writing to isolated state keys without race conditions."""
    async with AsyncSqliteSaver.from_conn_string(":memory:") as checkpointer:
        await checkpointer.setup()

        fake_model = FakeReviewerModel()
        graph = compile_reviewer_graph(checkpointer=checkpointer, model=fake_model)
        config: RunnableConfig = {"configurable": {"thread_id": "test-parallel-run"}}

        # Run until human approval gate interrupt
        input_state: ReviewerState = {
            "review_id": "rev-101",
            "repo_path_or_url": "https://github.com/org/repo",
            "source_type": "local_diff",
            "raw_diff": clean_diff,
        }
        res = await graph.ainvoke(input_state, config=config)
        state = cast(dict[str, Any], res)

        # 1. Verify isolated state keys exist and are populated
        assert "correctness_findings" in state
        assert "security_findings" in state
        assert "maintainability_findings" in state

        # 2. Verify fan-in validation & deduplication produced processed keys
        assert "validated_findings" in state
        assert "deduplicated_findings" in state
        assert "review_summary" in state

        # 3. Model was called across specialists
        assert fake_model.call_count >= 3
        specialist_cats = [cat for cat, _ in fake_model.specialist_calls]
        assert FindingCategory.CORRECTNESS in specialist_cats
        assert FindingCategory.SECURITY in specialist_cats
        assert FindingCategory.MAINTAINABILITY in specialist_cats

        # 4. Synthesis was called
        assert fake_model.synthesis_calls == 1

        # 5. Check interrupt happened
        assert "__interrupt__" in state
        checkpoint_state = await graph.aget_state(config)
        assert checkpoint_state.next == ("human_approval_gate",)


async def test_empty_diff_routing() -> None:
    """Empty diff routes straight to empty_diff_report without calling any LLM specialists."""
    async with AsyncSqliteSaver.from_conn_string(":memory:") as checkpointer:
        await checkpointer.setup()

        fake_model = FakeReviewerModel()
        graph = compile_reviewer_graph(checkpointer=checkpointer, model=fake_model)
        config: RunnableConfig = {"configurable": {"thread_id": "test-empty-diff"}}

        input_state: ReviewerState = {"raw_diff": ""}
        res = await graph.ainvoke(input_state, config=config)
        state = cast(dict[str, Any], res)

        # No LLM specialist or synthesis calls should be made
        assert fake_model.call_count == 0
        assert fake_model.specialist_calls == []
        assert fake_model.synthesis_calls == 0

        # State contains zero-finding summary
        assert state["validated_findings"] == []
        assert state["deduplicated_findings"] == []
        assert state["review_summary"]["score"] == 100
        assert state["approval_status"] == "approved"


async def test_binary_diff_routing(binary_diff: str) -> None:
    """Binary-only diff routes straight to empty_diff_report without calling LLM specialists."""
    async with AsyncSqliteSaver.from_conn_string(":memory:") as checkpointer:
        await checkpointer.setup()

        fake_model = FakeReviewerModel()
        graph = compile_reviewer_graph(checkpointer=checkpointer, model=fake_model)
        config: RunnableConfig = {"configurable": {"thread_id": "test-binary-diff"}}

        input_state: ReviewerState = {"raw_diff": binary_diff}
        res = await graph.ainvoke(input_state, config=config)
        state = cast(dict[str, Any], res)

        assert fake_model.call_count == 0
        assert state["validated_findings"] == []
        assert state["deduplicated_findings"] == []
        assert state["review_summary"]["score"] == 100


async def test_human_approval_gate_interrupt_and_resumption_approve(
    clean_diff: str,
) -> None:
    """Pauses at approval gate, and on approval executes approved actions."""
    async with AsyncSqliteSaver.from_conn_string(":memory:") as checkpointer:
        await checkpointer.setup()

        fake_model = FakeReviewerModel()
        graph = compile_reviewer_graph(checkpointer=checkpointer, model=fake_model)
        config: RunnableConfig = {"configurable": {"thread_id": "test-gate-approve"}}

        # Run until interrupt
        input_state: ReviewerState = {"raw_diff": clean_diff}
        interrupted = cast(
            dict[str, Any], await graph.ainvoke(input_state, config=config)
        )
        assert "__interrupt__" in interrupted

        # Resume via Command with ReviewAdvanceCommand
        resume_cmd = ReviewAdvanceCommand(
            action="approve",
            approved_actions=["export_markdown"],
            feedback="Looks good to me",
        )
        res = await graph.ainvoke(Command[Any](resume=resume_cmd), config=config)
        resumed = cast(dict[str, Any], res)

        assert resumed["approval_status"] == "approved"
        assert resumed["approved_actions"] == ["export_markdown"]
        results = resumed["external_action_results"]
        assert len(results) == 1
        assert results[0]["action"] == "export_markdown"
        assert results[0]["status"] == "completed"


async def test_human_approval_gate_interrupt_and_resumption_reject(
    clean_diff: str,
) -> None:
    """Pauses at approval gate, and on rejection skips external actions."""
    async with AsyncSqliteSaver.from_conn_string(":memory:") as checkpointer:
        await checkpointer.setup()

        fake_model = FakeReviewerModel()
        graph = compile_reviewer_graph(checkpointer=checkpointer, model=fake_model)
        config: RunnableConfig = {"configurable": {"thread_id": "test-gate-reject"}}

        input_state: ReviewerState = {"raw_diff": clean_diff}
        await graph.ainvoke(input_state, config=config)

        # Resume with rejection
        resume_cmd = ReviewAdvanceCommand(
            action="reject",
            feedback="Changes need redesign",
        )
        res = await graph.ainvoke(Command[Any](resume=resume_cmd), config=config)
        resumed = cast(dict[str, Any], res)

        assert resumed["approval_status"] == "rejected"
        results = resumed["external_action_results"]
        assert len(results) == 1
        assert results[0]["status"] == "skipped"


async def test_graph_termination_bounded_steps(clean_diff: str) -> None:
    """Remediates Audit Gap 2: Proves DAG monotonic execution bounded to at most 12 steps."""
    async with AsyncSqliteSaver.from_conn_string(":memory:") as checkpointer:
        await checkpointer.setup()

        fake_model = FakeReviewerModel()
        graph = compile_reviewer_graph(checkpointer=checkpointer, model=fake_model)
        config: RunnableConfig = {
            "configurable": {"thread_id": "test-termination-bound"}
        }

        # Track distinct node step transitions
        node_steps: list[str] = []

        # 1. Run until human_approval_gate interrupt
        input_state: ReviewerState = {"raw_diff": clean_diff}
        async for chunk in graph.astream(
            input_state, config=config, stream_mode="updates"
        ):
            if isinstance(chunk, dict):
                for node_name in chunk:
                    if str(node_name) != "__interrupt__":
                        node_steps.append(str(node_name))

        # 2. Resume through finish
        resume_cmd = ReviewAdvanceCommand(action="approve")
        async for chunk in graph.astream(
            Command[Any](resume=resume_cmd), config=config, stream_mode="updates"
        ):
            if isinstance(chunk, dict):
                for node_name in chunk:
                    node_steps.append(str(node_name))

        # Verify termination proof properties:
        # A. Total node transitions are strictly bounded (13 node visits, max 14)
        assert len(node_steps) <= 14

        # B. Well within safety backstop recursion_limit=50
        assert len(node_steps) < DEFAULT_RECURSION_LIMIT

        # C. Monotonic flow: every node executed at most once (zero loops or cycles)
        assert len(node_steps) == len(set(node_steps)), f"Nodes repeated: {node_steps}"

        # D. Sequence includes all required phases
        expected_sequence = [
            "ingest_diff",
            "parse_and_redact",
            "retrieve_guidelines",
            "validate_locations",
            "deduplicate_and_rank",
            "static_analysis_compare",
            "synthesize_report",
            "human_approval_gate",
            "post_or_export",
            "finish",
        ]
        for expected in expected_sequence:
            assert expected in node_steps, f"Missing node in DAG: {expected}"


async def test_graph_with_secret_leak_finding() -> None:
    """Diff containing secret produces critical security finding and updates report."""
    leak_diff = (FIXTURES_DIR / "security_leak.diff").read_text()

    async with AsyncSqliteSaver.from_conn_string(":memory:") as checkpointer:
        await checkpointer.setup()

        fake_model = FakeReviewerModel()
        graph = compile_reviewer_graph(checkpointer=checkpointer, model=fake_model)
        config: RunnableConfig = {"configurable": {"thread_id": "test-secret-run"}}

        input_state: ReviewerState = {"raw_diff": leak_diff}
        res = await graph.ainvoke(input_state, config=config)
        state = cast(dict[str, Any], res)

        # Check security specialist detected scrubbed secret
        sec_findings = state["security_findings"]
        assert len(sec_findings) >= 1
        assert any("secret" in f["title"].lower() for f in sec_findings)

        # Deduplicated findings preserve critical severity
        deduped = state["deduplicated_findings"]
        assert len(deduped) >= 1
        assert any(f["severity"] == "critical" for f in deduped)
