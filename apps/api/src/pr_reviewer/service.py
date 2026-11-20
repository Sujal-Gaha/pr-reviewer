"""Review orchestration service managing concurrency, persistence, and SSE streaming."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from pr_reviewer.clock import Clock, get_clock
from pr_reviewer.config import Settings, get_settings
from pr_reviewer.db.database import get_db_connection, init_db, resolve_db_path
from pr_reviewer.db.repositories import FindingRepository, ReviewRepository
from pr_reviewer.diff.parser import UnifiedDiffParser
from pr_reviewer.engine.graph import compile_reviewer_graph
from pr_reviewer.engine.state import ReviewerState
from pr_reviewer.errors import AppError, ReviewConflictError, ReviewNotFoundError
from pr_reviewer.github.client import GitHubClient
from pr_reviewer.github.poster import GitHubReviewPoster
from pr_reviewer.guidelines.store import GuidelineStore
from pr_reviewer.llm.fake import FakeReviewerModel
from pr_reviewer.llm.ollama import OllamaReviewerModel
from pr_reviewer.llm.protocol import ReviewerModel
from pr_reviewer.schemas.events import (
    AwaitingApprovalEvent,
    CompletedEvent,
    ErrorEvent,
    FindingDiscoveredEvent,
    NodeStartEvent,
    ReviewStreamEvent,
)
from pr_reviewer.schemas.findings import Finding, FindingDraft, ReviewSummary
from pr_reviewer.schemas.github import GitHubReviewCreate
from pr_reviewer.schemas.review import (
    ReviewAdvanceCommand,
    ReviewCreate,
    ReviewView,
    SourceType,
)

logger = logging.getLogger(__name__)


class ReviewerService:
    """Orchestrator for the LangGraph review engine, relational persistence, and event streams."""

    def __init__(
        self,
        settings: Settings | None = None,
        db_path: str | Path | None = None,
        checkpoint_path: str | Path | None = None,
        model: ReviewerModel | None = None,
        checkpointer: BaseCheckpointSaver[Any] | None = None,
        clock: Clock | None = None,
        guideline_store: GuidelineStore | None = None,
        github_client: GitHubClient | None = None,
        github_poster: GitHubReviewPoster | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.db_path = resolve_db_path(db_path or self.settings.database_path)
        self.checkpoint_path = resolve_db_path(
            checkpoint_path or self.settings.checkpoint_path
        )
        self.clock = clock or get_clock()
        self.guideline_store = guideline_store or GuidelineStore(
            persist_directory=self.settings.chroma_path
        )
        self.github_client = github_client
        self.github_poster = github_poster

        # Model configuration
        if model is not None:
            self.model = model
        elif os.environ.get("REVIEWER_USE_FAKE_MODEL", "").lower() in (
            "true",
            "1",
            "yes",
        ):
            self.model = FakeReviewerModel()
        else:
            self.model = OllamaReviewerModel(
                base_url=self.settings.ollama_base_url,
                model=self.settings.ollama_model,
                timeout_seconds=self.settings.llm_timeout_seconds,
                max_retries=self.settings.llm_max_retries,
            )

        # Checkpointer & Graph state
        self.checkpointer: BaseCheckpointSaver[Any] | None = checkpointer
        self._checkpointer_ctx: Any = None
        self.graph: CompiledStateGraph[ReviewerState, Any, Any, Any] | None = None

        # Concurrency & Event Management
        self._locks: dict[str, asyncio.Lock] = {}
        self._background_tasks: set[asyncio.Task[Any]] = set()
        self._event_history: dict[str, list[ReviewStreamEvent]] = {}
        self._subscribers: dict[str, list[asyncio.Queue[ReviewStreamEvent | None]]] = {}

    async def initialize(self) -> None:
        """Initialize database schema, checkpointer connection, and compiled graph."""
        await init_db(self.db_path)

        if self.github_client is None:
            self.github_client = GitHubClient(token=self.settings.github_token)
        if self.github_poster is None:
            self.github_poster = GitHubReviewPoster(client=self.github_client)

        if self.checkpointer is None:
            self._checkpointer_ctx = AsyncSqliteSaver.from_conn_string(
                self.checkpoint_path
            )
            self.checkpointer = await self._checkpointer_ctx.__aenter__()

        setup_fn = getattr(self.checkpointer, "setup", None)
        if callable(setup_fn):
            await setup_fn()

        self.graph = compile_reviewer_graph(
            checkpointer=self.checkpointer,
            model=self.model,
            max_diff_size_kb=self.settings.max_diff_size_kb,
            guideline_store=self.guideline_store,
            github_client=self.github_client,
            github_poster=self.github_poster,
        )

    async def close(self) -> None:
        """Clean up background tasks and checkpointer resources."""
        # Cancel any pending background tasks
        for task in list(self._background_tasks):
            task.cancel()
        if self._background_tasks:
            await asyncio.gather(*self._background_tasks, return_exceptions=True)

        if self.github_client is not None:
            await self.github_client.close()

        if self._checkpointer_ctx:
            await self._checkpointer_ctx.__aexit__(None, None, None)
            self._checkpointer_ctx = None

    def _get_or_create_lock(self, review_id: str) -> asyncio.Lock:
        if review_id not in self._locks:
            self._locks[review_id] = asyncio.Lock()
        return self._locks[review_id]

    @asynccontextmanager
    async def _acquire_lock(self, review_id: str) -> AsyncIterator[None]:
        """Acquire per-review lock. If currently held, immediately raise 409 Conflict."""
        lock = self._get_or_create_lock(review_id)
        if lock.locked():
            raise ReviewConflictError(
                f"Review session {review_id} is currently processing another operation"
            )
        async with lock:
            yield

    def _emit_event(self, review_id: str, event: ReviewStreamEvent) -> None:
        """Record event in historical buffer and push to all active subscriber queues."""
        history = self._event_history.setdefault(review_id, [])
        history.append(event)
        for queue in list(self._subscribers.get(review_id, [])):
            queue.put_nowait(event)

    async def create_and_start_review(self, payload: ReviewCreate) -> ReviewView:
        """Initiate review, record relational entities, and spawn background processing."""
        # 1. Parse and validate diff
        parser = UnifiedDiffParser(max_size_kb=self.settings.max_diff_size_kb)
        ingest_result = parser.parse(payload.raw_diff)
        file_diffs = ingest_result.files
        raw_diff_hash = hashlib.sha256(payload.raw_diff.encode("utf-8")).hexdigest()
        review_id = str(uuid.uuid4())

        # 2. Persist initial review and changed files in SQLite
        async with get_db_connection(self.db_path) as conn:
            repo = ReviewRepository(conn, self.clock)
            if payload.repository_id:
                repo_name = payload.repository_id.split("/")[-1]
                path_or_url = payload.repo_path_or_url or payload.repository_id
                vcs_type = "github" if payload.source_type == "github_pr" else "git"
                await conn.execute(
                    """
                    INSERT OR IGNORE INTO repositories (id, name, vcs_type, path_or_url, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        payload.repository_id,
                        repo_name,
                        vcs_type,
                        path_or_url,
                        self.clock.now().isoformat(),
                    ),
                )
            review_view = await repo.create_review(
                review_id=review_id,
                title=payload.title,
                source_type=payload.source_type,
                raw_diff_hash=raw_diff_hash,
                repository_id=payload.repository_id,
                status="pending",
            )
            await repo.add_review_files(review_id, file_diffs)

        # 3. Launch background execution task
        task = asyncio.create_task(
            self._run_review(
                review_id=review_id,
                raw_diff=payload.raw_diff,
                guidelines=payload.guidelines,
                source_type=payload.source_type,
                repo_path_or_url=payload.repo_path_or_url or "",
            )
        )
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)

        return review_view

    async def create_and_start_github_review(
        self, payload: GitHubReviewCreate
    ) -> ReviewView:
        """Initiate review from GitHub PR: fetch metadata & diff, persist, and run background analysis."""
        if self.github_client is None:
            await self.initialize()
        assert self.github_client is not None

        owner, repo, pull_number = payload.resolve_target()

        # 1. Fetch metadata and diff read-only from GitHub API
        pr_metadata = await self.github_client.get_pull_request(
            owner, repo, pull_number
        )
        raw_diff = await self.github_client.get_pull_request_diff(
            owner, repo, pull_number
        )

        pr_title = pr_metadata.get("title") or f"PR #{pull_number}: {owner}/{repo}"
        html_url = pr_metadata.get(
            "html_url", f"https://github.com/{owner}/{repo}/pull/{pull_number}"
        )

        # 2. Delegate to create_and_start_review with source_type="github_pr"
        review_create = ReviewCreate(
            repository_id=f"{owner}/{repo}",
            title=pr_title,
            source_type="github_pr",
            raw_diff=raw_diff,
            repo_path_or_url=html_url,
            guidelines=payload.guidelines,
        )
        return await self.create_and_start_review(review_create)

    async def _run_review(
        self,
        review_id: str,
        raw_diff: str,
        guidelines: list[str],
        source_type: SourceType = "local_diff",
        repo_path_or_url: str = "",
    ) -> None:
        """Background worker executing graph streaming and handling pause at human gate."""
        try:
            async with self._acquire_lock(review_id):
                if self.graph is None:
                    await self.initialize()
                assert self.graph is not None

                async with get_db_connection(self.db_path) as conn:
                    repo = ReviewRepository(conn, self.clock)
                    await repo.update_review_status(review_id, status="analyzing")

                self._emit_event(
                    review_id,
                    NodeStartEvent(review_id=review_id, node="ingest_diff"),
                )

                input_state: ReviewerState = {
                    "review_id": review_id,
                    "repo_path_or_url": repo_path_or_url,
                    "source_type": source_type,
                    "raw_diff": raw_diff,
                }
                if guidelines:
                    input_state["guidelines"] = [{"content": g} for g in guidelines]

                config: RunnableConfig = {
                    "configurable": {
                        "thread_id": review_id,
                        "github_client": self.github_client,
                        "github_poster": self.github_poster,
                    }
                }

                # Stream updates through graph nodes
                async for chunk in self.graph.astream(
                    input_state, config=config, stream_mode="updates"
                ):
                    for node_name, node_output in chunk.items():
                        self._emit_event(
                            review_id,
                            NodeStartEvent(review_id=review_id, node=node_name),
                        )
                        # Emit discovered findings once validated and deduplicated
                        if (
                            node_name == "deduplicate_and_rank"
                            and "deduplicated_findings" in node_output
                        ):
                            for f_raw in node_output["deduplicated_findings"]:
                                draft = FindingDraft.model_validate(f_raw)
                                self._emit_event(
                                    review_id,
                                    FindingDiscoveredEvent(
                                        review_id=review_id, finding=draft
                                    ),
                                )

                # Inspect execution state post-stream
                state_snapshot = await self.graph.aget_state(config)
                values = state_snapshot.values

                if state_snapshot.next == ("human_approval_gate",):
                    raw_summary = values.get("review_summary", {})
                    raw_findings = values.get("deduplicated_findings", [])
                    summary_obj = (
                        ReviewSummary.model_validate(raw_summary)
                        if raw_summary
                        else None
                    )
                    summary_json = (
                        summary_obj.model_dump_json() if summary_obj else None
                    )
                    risk_score = summary_obj.overall_risk if summary_obj else None
                    summary_markdown = (
                        summary_obj.executive_summary if summary_obj else ""
                    )

                    findings: list[Finding] = []
                    for f_raw in raw_findings:
                        draft = FindingDraft.model_validate(f_raw)
                        findings.append(Finding.from_draft(draft, review_id=review_id))

                    async with get_db_connection(self.db_path) as conn:
                        repo = ReviewRepository(conn, self.clock)
                        finding_repo = FindingRepository(conn, self.clock)
                        await finding_repo.create_findings(review_id, findings)
                        await repo.update_review_status(
                            review_id,
                            status="awaiting_approval",
                            summary_markdown=summary_markdown,
                            risk_score=risk_score,
                            summary_json=summary_json,
                        )

                    self._emit_event(
                        review_id,
                        AwaitingApprovalEvent(
                            review_id=review_id,
                            summary=summary_obj or raw_summary,
                        ),
                    )
                elif not state_snapshot.next:
                    # Completed execution (empty or binary diff path)
                    raw_summary = values.get("review_summary", {})
                    summary_obj = (
                        ReviewSummary.model_validate(raw_summary)
                        if raw_summary
                        else None
                    )
                    summary_json = (
                        summary_obj.model_dump_json() if summary_obj else None
                    )
                    risk_score = summary_obj.overall_risk if summary_obj else None
                    summary_markdown = (
                        summary_obj.executive_summary if summary_obj else ""
                    )

                    async with get_db_connection(self.db_path) as conn:
                        repo = ReviewRepository(conn, self.clock)
                        await repo.update_review_status(
                            review_id,
                            status="completed",
                            summary_markdown=summary_markdown,
                            risk_score=risk_score,
                            summary_json=summary_json,
                        )

                    self._emit_event(
                        review_id,
                        CompletedEvent(
                            review_id=review_id,
                            summary=summary_obj or raw_summary,
                            findings_count=0,
                        ),
                    )
        except Exception as exc:
            logger.exception("Review background run failed for review_id %s", review_id)
            try:
                async with get_db_connection(self.db_path) as conn:
                    repo = ReviewRepository(conn, self.clock)
                    await repo.update_review_status(review_id, status="failed")
            except Exception:
                logger.exception("Failed to update status to failed for %s", review_id)

            self._emit_event(
                review_id,
                ErrorEvent(review_id=review_id, detail=str(exc), code="review_failed"),
            )

    async def advance_review(
        self, review_id: str, command: ReviewAdvanceCommand
    ) -> ReviewView:
        """Resume execution from human approval gate and run through to completion."""
        async with self._acquire_lock(review_id):
            if self.graph is None:
                await self.initialize()
            assert self.graph is not None

            async with get_db_connection(self.db_path) as conn:
                repo = ReviewRepository(conn, self.clock)
                review = await repo.get_review(review_id)

            if review is None:
                raise ReviewNotFoundError(review_id)

            if review.status != "awaiting_approval":
                raise AppError(
                    detail=f"Review session {review_id} is not awaiting approval (current status: {review.status})",
                    code="invalid_state",
                    status_code=400,
                )

            async with get_db_connection(self.db_path) as conn:
                repo = ReviewRepository(conn, self.clock)
                await repo.update_review_status(review_id, status="analyzing")

            self._emit_event(
                review_id,
                NodeStartEvent(review_id=review_id, node="human_approval_gate"),
            )

            config: RunnableConfig = {
                "configurable": {
                    "thread_id": review_id,
                    "github_client": self.github_client,
                    "github_poster": self.github_poster,
                }
            }

            # Resume execution by passing Command to LangGraph
            async for chunk in self.graph.astream(
                Command[Any](resume=command), config=config, stream_mode="updates"
            ):
                for node_name, _ in chunk.items():
                    self._emit_event(
                        review_id,
                        NodeStartEvent(review_id=review_id, node=node_name),
                    )

            state_snapshot = await self.graph.aget_state(config)
            values = state_snapshot.values
            raw_summary = values.get("review_summary", {})
            raw_findings = values.get("deduplicated_findings", [])
            summary_obj = (
                ReviewSummary.model_validate(raw_summary) if raw_summary else None
            )
            summary_json = summary_obj.model_dump_json() if summary_obj else None
            risk_score = summary_obj.overall_risk if summary_obj else None
            summary_markdown = summary_obj.executive_summary if summary_obj else ""

            async with get_db_connection(self.db_path) as conn:
                repo = ReviewRepository(conn, self.clock)
                await repo.update_review_status(
                    review_id,
                    status="completed",
                    summary_markdown=summary_markdown,
                    risk_score=risk_score,
                    summary_json=summary_json,
                )
                updated_view = await repo.get_review(review_id)

            self._emit_event(
                review_id,
                CompletedEvent(
                    review_id=review_id,
                    summary=summary_obj or raw_summary,
                    findings_count=len(raw_findings),
                ),
            )

            if updated_view is None:
                raise ReviewNotFoundError(review_id)
            return updated_view

    async def get_review(self, review_id: str) -> ReviewView:
        """Fetch review session by identifier, raising 404 if not found."""
        async with get_db_connection(self.db_path) as conn:
            repo = ReviewRepository(conn, self.clock)
            review = await repo.get_review(review_id)

        if review is None:
            raise ReviewNotFoundError(review_id)
        return review

    async def list_reviews(self, limit: int = 50) -> list[ReviewView]:
        """List recent review sessions."""
        async with get_db_connection(self.db_path) as conn:
            repo = ReviewRepository(conn, self.clock)
            return await repo.list_reviews(limit=limit)

    async def subscribe_events(
        self, review_id: str, auto_close: bool = True
    ) -> AsyncIterator[ReviewStreamEvent]:
        """Subscribe to real-time events for a review with historical event replay."""
        # Ensure review exists
        async with get_db_connection(self.db_path) as conn:
            repo = ReviewRepository(conn, self.clock)
            review = await repo.get_review(review_id)

        if review is None:
            raise ReviewNotFoundError(review_id)

        # Snapshot historical events first to prevent duplicate event delivery
        history = list(self._event_history.get(review_id, []))
        queue: asyncio.Queue[ReviewStreamEvent | None] = asyncio.Queue()
        subscribers = self._subscribers.setdefault(review_id, [])
        subscribers.append(queue)

        try:
            last_event: ReviewStreamEvent | None = None
            for event in history:
                yield event
                last_event = event

            # If review is already in terminal or approval state, close the stream
            if auto_close and isinstance(
                last_event, (AwaitingApprovalEvent, CompletedEvent, ErrorEvent)
            ):
                return

            # Listen for subsequent live events
            while True:
                try:
                    raw_event: ReviewStreamEvent | None = await asyncio.wait_for(
                        queue.get(), timeout=30.0
                    )
                except TimeoutError:
                    break
                if raw_event is None:
                    break
                yield raw_event
                if auto_close and isinstance(
                    raw_event, (AwaitingApprovalEvent, CompletedEvent, ErrorEvent)
                ):
                    break
        finally:
            if review_id in self._subscribers:
                try:
                    self._subscribers[review_id].remove(queue)
                    if not self._subscribers[review_id]:
                        del self._subscribers[review_id]
                except ValueError:
                    pass
