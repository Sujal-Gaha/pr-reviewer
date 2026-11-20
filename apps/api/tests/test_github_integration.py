"""Comprehensive automated tests for GitHub PR integration and Zero-Posting Barrier."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command

from pr_reviewer.api.app import create_app
from pr_reviewer.config import Settings
from pr_reviewer.engine.graph import compile_reviewer_graph
from pr_reviewer.engine.state import ReviewerState
from pr_reviewer.errors import (
    GitHubAuthError,
    GitHubNotFoundError,
    GitHubRateLimitError,
)
from pr_reviewer.github.client import GitHubClient
from pr_reviewer.github.poster import GitHubReviewPoster
from pr_reviewer.guidelines.store import GuidelineStore
from pr_reviewer.llm.fake import FakeReviewerModel
from pr_reviewer.schemas.findings import (
    FindingCategory,
    FindingDraft,
    ReviewSummary,
    Severity,
)
from pr_reviewer.schemas.github import parse_github_target
from pr_reviewer.schemas.review import ReviewAdvanceCommand
from pr_reviewer.service import ReviewerService

SAMPLE_DIFF = """diff --git a/src/app.py b/src/app.py
index e69de29..49b61e0 100644
--- a/src/app.py
+++ b/src/app.py
@@ -1,3 +1,5 @@
+def greet(name: str) -> str:
+    return f"Hello, {name}!"
"""


@pytest.fixture
def sample_findings() -> list[FindingDraft]:
    return [
        FindingDraft(
            category=FindingCategory.CORRECTNESS,
            severity=Severity.HIGH,
            file_path="src/app.py",
            line_start=1,
            line_end=2,
            title="Potential Greeting Vulnerability",
            description="String interpolation without escaping.",
            suggestion='return f"Hello, {html.escape(name)}!"',
            confidence_score=0.95,
            rule_id="SEC-001",
        ),
        FindingDraft(
            category=FindingCategory.MAINTAINABILITY,
            severity=Severity.INFO,
            file_path="src/app.py",
            line_start=0,
            line_end=0,
            title="File Header Note",
            description="Consider adding a module docstring at top of file.",
            confidence_score=0.70,
            rule_id="STYLE-002",
        ),
    ]


@pytest.fixture
def sample_summary() -> ReviewSummary:
    return ReviewSummary(
        overall_risk="low",
        executive_summary="Code looks clean with minor suggestions.",
        key_recommendations=["Add module docstring", "Escape user inputs"],
        category_counts={
            FindingCategory.CORRECTNESS.value: 1,
            FindingCategory.SECURITY.value: 0,
            FindingCategory.MAINTAINABILITY.value: 1,
        },
    )


# =========================================================================
# 1. Target Parser Tests
# =========================================================================


def test_parse_github_target_valid_urls() -> None:
    owner, repo, pr = parse_github_target(
        "https://github.com/octocat/Hello-World/pull/42"
    )
    assert (owner, repo, pr) == ("octocat", "Hello-World", 42)

    owner, repo, pr = parse_github_target("http://github.com/my-org/my_repo/pull/1001/")
    assert (owner, repo, pr) == ("my-org", "my_repo", 1001)

    owner, repo, pr = parse_github_target("octocat/Spoon-Knife#99")
    assert (owner, repo, pr) == ("octocat", "Spoon-Knife", 99)


def test_parse_github_target_invalid() -> None:
    with pytest.raises(ValueError, match="Invalid GitHub PR target format"):
        parse_github_target("not-a-valid-target")

    with pytest.raises(ValueError, match="Invalid GitHub PR target format"):
        parse_github_target("https://gitlab.com/owner/repo/merge_requests/1")


# =========================================================================
# 2. GitHubClient Tests (Read-Only Ingestion & Mock Transport)
# =========================================================================


@pytest.mark.asyncio
async def test_github_client_fetch_pr_and_diff() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("X-GitHub-Api-Version") == "2022-11-28"
        assert request.headers.get("User-Agent") == "AI-PR-Reviewer"

        if request.url.path == "/repos/octocat/Hello-World/pulls/42":
            if request.headers.get("Accept") == "application/vnd.github.v3.diff":
                return httpx.Response(200, text=SAMPLE_DIFF, request=request)
            return httpx.Response(
                200,
                json={
                    "id": 12345,
                    "title": "Add greeting feature",
                    "head": {"sha": "fedcba9876543210"},
                    "html_url": "https://github.com/octocat/Hello-World/pull/42",
                },
                request=request,
            )
        return httpx.Response(404, request=request)

    transport = httpx.MockTransport(handler)
    async with GitHubClient(token="ghp_dummy_token", transport=transport) as client:
        pr_meta = await client.get_pull_request("octocat", "Hello-World", 42)
        assert pr_meta["title"] == "Add greeting feature"
        assert pr_meta["head"]["sha"] == "fedcba9876543210"

        diff_text = await client.get_pull_request_diff("octocat", "Hello-World", 42)
        assert "def greet" in diff_text


@pytest.mark.asyncio
async def test_github_client_auth_header_propagation() -> None:
    captured_headers: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_headers.update(dict(request.headers))
        return httpx.Response(200, json={"title": "PR"}, request=request)

    # 1. With token
    transport1 = httpx.MockTransport(handler)
    async with GitHubClient(token="ghp_secret_key_123", transport=transport1) as client:
        await client.get_pull_request("owner", "repo", 1)
        assert captured_headers.get("authorization") == "Bearer ghp_secret_key_123"

    # 2. Without token
    captured_headers.clear()
    transport2 = httpx.MockTransport(handler)
    async with GitHubClient(token=None, transport=transport2) as client:
        await client.get_pull_request("owner", "repo", 1)
        assert "authorization" not in captured_headers


@pytest.mark.asyncio
async def test_github_client_rate_limiting() -> None:
    def handler_429(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, text="Too Many Requests", request=request)

    async with GitHubClient(transport=httpx.MockTransport(handler_429)) as client:
        with pytest.raises(GitHubRateLimitError) as exc_info:
            await client.get_pull_request("owner", "repo", 1)
        assert exc_info.value.status_code == 429
        assert exc_info.value.code == "github_rate_limit"

    def handler_403_rate_limit(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            headers={"x-ratelimit-remaining": "0"},
            text="API rate limit exceeded",
            request=request,
        )

    async with GitHubClient(
        transport=httpx.MockTransport(handler_403_rate_limit)
    ) as client:
        with pytest.raises(GitHubRateLimitError) as exc_info:
            await client.get_pull_request_diff("owner", "repo", 1)
        assert exc_info.value.status_code == 429


@pytest.mark.asyncio
async def test_github_client_unauthorized() -> None:
    def handler_401(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401, text='{"message": "Bad credentials"}', request=request
        )

    async with GitHubClient(
        token="invalid_token", transport=httpx.MockTransport(handler_401)
    ) as client:
        with pytest.raises(GitHubAuthError) as exc_info:
            await client.get_pull_request("owner", "repo", 1)
        assert exc_info.value.status_code == 401
        assert exc_info.value.code == "github_unauthorized"


@pytest.mark.asyncio
async def test_github_client_not_found() -> None:
    def handler_404(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, text='{"message": "Not Found"}', request=request)

    async with GitHubClient(transport=httpx.MockTransport(handler_404)) as client:
        with pytest.raises(GitHubNotFoundError) as exc_info:
            await client.get_pull_request("owner", "repo", 9999)
        assert exc_info.value.status_code == 404
        assert exc_info.value.code == "github_not_found"


# =========================================================================
# 3. GitHubReviewPoster Formatting & Filtering Tests
# =========================================================================


def test_poster_format_executive_summary(
    sample_summary: ReviewSummary, sample_findings: list[FindingDraft]
) -> None:
    poster = GitHubReviewPoster()
    summary_md = poster.format_executive_summary(sample_summary, sample_findings)

    assert "## 🤖 AI Code Review Summary" in summary_md
    assert "**Overall Risk Assessment:** `LOW`" in summary_md
    assert "Code looks clean with minor suggestions." in summary_md
    assert "### Key Recommendations" in summary_md
    assert "- Add module docstring" in summary_md
    assert "### 📄 General & File-Level Notes" in summary_md
    assert "File Header Note" in summary_md


def test_poster_format_inline_comments(sample_findings: list[FindingDraft]) -> None:
    poster = GitHubReviewPoster()
    comments = poster.create_inline_comments(sample_findings)

    # Only findings with line_start > 0 or line_end > 0 should be formatted as inline comments
    assert len(comments) == 1
    comment = comments[0]
    assert comment["path"] == "src/app.py"
    assert comment["line"] == 2
    assert comment["side"] == "RIGHT"
    assert "### 🔍 [HIGH] Potential Greeting Vulnerability" in comment["body"]
    assert "```suggestion" in comment["body"]
    assert "html.escape(name)" in comment["body"]


# =========================================================================
# 4. Zero-Posting Barrier Enforcement in LangGraph Engine
# =========================================================================


@pytest.mark.asyncio
async def test_zero_posting_barrier_on_rejection(tmp_path: Path) -> None:
    db_file = tmp_path / "checkpoints.db"
    checkpointer_ctx = AsyncSqliteSaver.from_conn_string(str(db_file))
    checkpointer = await checkpointer_ctx.__aenter__()
    await checkpointer.setup()

    post_calls: list[dict[str, Any]] = []

    def post_handler(request: httpx.Request) -> httpx.Response:
        post_calls.append({"url": str(request.url), "method": request.method})
        return httpx.Response(200, json={"id": 1}, request=request)

    client = GitHubClient(token="ghp_test", transport=httpx.MockTransport(post_handler))
    poster = GitHubReviewPoster(client=client)

    graph = compile_reviewer_graph(
        checkpointer=checkpointer,
        model=FakeReviewerModel(),
        github_client=client,
        github_poster=poster,
    )
    thread_id = "test-barrier-reject"
    config: RunnableConfig = {
        "configurable": {
            "thread_id": thread_id,
            "github_client": client,
            "github_poster": poster,
        }
    }

    # Step 1: Run to interrupt gate
    input_state: ReviewerState = {
        "review_id": thread_id,
        "repo_path_or_url": "https://github.com/octocat/Hello-World/pull/42",
        "source_type": "github_pr",
        "raw_diff": SAMPLE_DIFF,
    }
    interrupted = await graph.ainvoke(input_state, config=config)
    assert "__interrupt__" in interrupted

    # Step 2: Resume with rejection (Zero-Posting Barrier Must Hold)
    resume_cmd = ReviewAdvanceCommand(
        action="reject",
        feedback="Security vulnerabilities must be addressed.",
    )
    resumed = await graph.ainvoke(Command[Any](resume=resume_cmd), config=config)

    assert resumed["approval_status"] == "rejected"
    assert len(post_calls) == 0  # CRITICAL: ZERO external POST requests
    results = resumed["external_action_results"]
    assert len(results) == 1
    assert results[0]["status"] == "skipped"

    await client.close()
    await checkpointer_ctx.__aexit__(None, None, None)


@pytest.mark.asyncio
async def test_zero_posting_barrier_approve_without_post_action(tmp_path: Path) -> None:
    db_file = tmp_path / "checkpoints.db"
    checkpointer_ctx = AsyncSqliteSaver.from_conn_string(str(db_file))
    checkpointer = await checkpointer_ctx.__aenter__()
    await checkpointer.setup()

    post_calls: list[dict[str, Any]] = []

    def post_handler(request: httpx.Request) -> httpx.Response:
        post_calls.append({"url": str(request.url)})
        return httpx.Response(200, json={"id": 1}, request=request)

    client = GitHubClient(token="ghp_test", transport=httpx.MockTransport(post_handler))
    poster = GitHubReviewPoster(client=client)

    graph = compile_reviewer_graph(
        checkpointer=checkpointer,
        model=FakeReviewerModel(),
        github_client=client,
        github_poster=poster,
    )
    thread_id = "test-barrier-approve-no-post"
    config: RunnableConfig = {
        "configurable": {
            "thread_id": thread_id,
            "github_client": client,
            "github_poster": poster,
        }
    }

    input_state: ReviewerState = {
        "review_id": thread_id,
        "repo_path_or_url": "https://github.com/octocat/Hello-World/pull/42",
        "source_type": "github_pr",
        "raw_diff": SAMPLE_DIFF,
    }
    await graph.ainvoke(input_state, config=config)

    # Approve with only export_markdown
    resume_cmd = ReviewAdvanceCommand(
        action="approve",
        approved_actions=["export_markdown"],
    )
    resumed = await graph.ainvoke(Command[Any](resume=resume_cmd), config=config)

    assert resumed["approval_status"] == "approved"
    assert len(post_calls) == 0  # CRITICAL: post_github was not approved, zero posts!
    results = resumed["external_action_results"]
    assert len(results) == 1
    assert results[0]["action"] == "export_markdown"
    assert results[0]["status"] == "completed"

    await client.close()
    await checkpointer_ctx.__aexit__(None, None, None)


@pytest.mark.asyncio
async def test_successful_github_post_on_explicit_approval(tmp_path: Path) -> None:
    db_file = tmp_path / "checkpoints.db"
    checkpointer_ctx = AsyncSqliteSaver.from_conn_string(str(db_file))
    checkpointer = await checkpointer_ctx.__aenter__()
    await checkpointer.setup()

    post_payloads: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if (
            request.method == "GET"
            and request.url.path == "/repos/octocat/Hello-World/pulls/42"
        ):
            return httpx.Response(
                200, json={"head": {"sha": "sha_head_123"}}, request=request
            )
        if request.method == "POST" and "/reviews" in request.url.path:
            body = json.loads(request.content.decode("utf-8"))
            post_payloads.append(body)
            return httpx.Response(200, json={"id": 999}, request=request)
        return httpx.Response(404, request=request)

    client = GitHubClient(
        token="ghp_test_token", transport=httpx.MockTransport(handler)
    )
    poster = GitHubReviewPoster(client=client)

    graph = compile_reviewer_graph(
        checkpointer=checkpointer,
        model=FakeReviewerModel(),
        github_client=client,
        github_poster=poster,
    )
    thread_id = "test-approve-and-post"
    config: RunnableConfig = {
        "configurable": {
            "thread_id": thread_id,
            "github_client": client,
            "github_poster": poster,
        }
    }

    input_state: ReviewerState = {
        "review_id": thread_id,
        "repo_path_or_url": "https://github.com/octocat/Hello-World/pull/42",
        "source_type": "github_pr",
        "raw_diff": SAMPLE_DIFF,
    }
    await graph.ainvoke(input_state, config=config)

    # Resume with explicit post_github approval
    resume_cmd = ReviewAdvanceCommand(
        action="approve",
        approved_actions=["post_github"],
    )
    resumed = await graph.ainvoke(Command[Any](resume=resume_cmd), config=config)

    assert resumed["approval_status"] == "approved"
    assert len(post_payloads) == 1
    payload = post_payloads[0]
    assert payload["commit_id"] == "sha_head_123"
    assert "## 🤖 AI Code Review Summary" in payload["body"]

    results = resumed["external_action_results"]
    assert len(results) == 1
    assert results[0]["action"] == "post_github"
    assert results[0]["status"] == "completed"
    assert results[0]["review_id"] == "999"

    await client.close()
    await checkpointer_ctx.__aexit__(None, None, None)


@pytest.mark.asyncio
async def test_posting_simulation_mode_without_token(tmp_path: Path) -> None:
    db_file = tmp_path / "checkpoints.db"
    checkpointer_ctx = AsyncSqliteSaver.from_conn_string(str(db_file))
    checkpointer = await checkpointer_ctx.__aenter__()
    await checkpointer.setup()

    # Zero token configured
    client = GitHubClient(token=None)
    poster = GitHubReviewPoster(client=client)

    graph = compile_reviewer_graph(
        checkpointer=checkpointer,
        model=FakeReviewerModel(),
        github_client=client,
        github_poster=poster,
    )
    thread_id = "test-simulation-mode"
    config: RunnableConfig = {
        "configurable": {
            "thread_id": thread_id,
            "github_client": client,
            "github_poster": poster,
        }
    }

    input_state: ReviewerState = {
        "review_id": thread_id,
        "repo_path_or_url": "https://github.com/octocat/Hello-World/pull/42",
        "source_type": "github_pr",
        "raw_diff": SAMPLE_DIFF,
    }
    await graph.ainvoke(input_state, config=config)

    resume_cmd = ReviewAdvanceCommand(
        action="approve",
        approved_actions=["post_github"],
    )
    resumed = await graph.ainvoke(Command[Any](resume=resume_cmd), config=config)

    results = resumed["external_action_results"]
    assert len(results) == 1
    assert results[0]["action"] == "post_github"
    assert results[0]["status"] == "simulated"

    await client.close()
    await checkpointer_ctx.__aexit__(None, None, None)


@pytest.mark.asyncio
async def test_modify_action_with_post_github(tmp_path: Path) -> None:
    db_file = tmp_path / "checkpoints.db"
    checkpointer_ctx = AsyncSqliteSaver.from_conn_string(str(db_file))
    checkpointer = await checkpointer_ctx.__aenter__()
    await checkpointer.setup()

    post_payloads: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(
                200, json={"head": {"sha": "sha_mod_123"}}, request=request
            )
        if request.method == "POST":
            post_payloads.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(200, json={"id": 888}, request=request)
        return httpx.Response(404, request=request)

    client = GitHubClient(token="ghp_test", transport=httpx.MockTransport(handler))
    poster = GitHubReviewPoster(client=client)

    graph = compile_reviewer_graph(
        checkpointer=checkpointer,
        model=FakeReviewerModel(),
        github_client=client,
        github_poster=poster,
    )
    thread_id = "test-modify-post"
    config: RunnableConfig = {
        "configurable": {
            "thread_id": thread_id,
            "github_client": client,
            "github_poster": poster,
        }
    }

    input_state: ReviewerState = {
        "review_id": thread_id,
        "repo_path_or_url": "https://github.com/octocat/Hello-World/pull/42",
        "source_type": "github_pr",
        "raw_diff": SAMPLE_DIFF,
    }
    await graph.ainvoke(input_state, config=config)

    # Resume with action="modify"
    modified_summary = {
        "overall_risk": "critical",
        "executive_summary": "Human amended executive summary: blocking release due to critical bug.",
        "key_recommendations": ["Do not merge until patched"],
    }
    resume_cmd = ReviewAdvanceCommand(
        action="modify",
        approved_actions=["post_github"],
        modified_summary=modified_summary,
    )
    resumed = await graph.ainvoke(Command[Any](resume=resume_cmd), config=config)

    assert resumed["approval_status"] == "modified"
    assert len(post_payloads) == 1
    assert "blocking release due to critical bug" in post_payloads[0]["body"]

    await client.close()
    await checkpointer_ctx.__aexit__(None, None, None)


@pytest.mark.asyncio
async def test_post_github_error_containment(tmp_path: Path) -> None:
    db_file = tmp_path / "checkpoints.db"
    checkpointer_ctx = AsyncSqliteSaver.from_conn_string(str(db_file))
    checkpointer = await checkpointer_ctx.__aenter__()
    await checkpointer.setup()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(
                200, json={"head": {"sha": "sha_fail"}}, request=request
            )
        # GitHub API returns 422 Unprocessable Entity
        return httpx.Response(
            422,
            text="Validation Failed: line must be part of the diff",
            request=request,
        )

    client = GitHubClient(token="ghp_test", transport=httpx.MockTransport(handler))
    poster = GitHubReviewPoster(client=client)

    graph = compile_reviewer_graph(
        checkpointer=checkpointer,
        model=FakeReviewerModel(),
        github_client=client,
        github_poster=poster,
    )
    thread_id = "test-error-containment"
    config: RunnableConfig = {
        "configurable": {
            "thread_id": thread_id,
            "github_client": client,
            "github_poster": poster,
        }
    }

    input_state: ReviewerState = {
        "review_id": thread_id,
        "repo_path_or_url": "https://github.com/octocat/Hello-World/pull/42",
        "source_type": "github_pr",
        "raw_diff": SAMPLE_DIFF,
    }
    await graph.ainvoke(input_state, config=config)

    resume_cmd = ReviewAdvanceCommand(
        action="approve",
        approved_actions=["post_github"],
    )
    resumed = await graph.ainvoke(Command[Any](resume=resume_cmd), config=config)

    # Graph must finish cleanly without crashing
    results = resumed["external_action_results"]
    assert len(results) == 1
    assert results[0]["action"] == "post_github"
    assert results[0]["status"] == "failed"
    assert "Validation Failed" in results[0]["details"]

    await client.close()
    await checkpointer_ctx.__aexit__(None, None, None)


# =========================================================================
# 5. REST API Route Integration (/api/github/reviews)
# =========================================================================


@pytest.mark.asyncio
async def test_api_github_reviews_success(tmp_path: Path) -> None:
    db_path = tmp_path / "test_api_gh.db"
    chk_path = tmp_path / "test_api_chk.db"

    def gh_handler(request: httpx.Request) -> httpx.Response:
        if request.headers.get("Accept") == "application/vnd.github.v3.diff":
            return httpx.Response(200, text=SAMPLE_DIFF, request=request)
        return httpx.Response(
            200,
            json={
                "id": 4242,
                "title": "Feature: Add greeting",
                "head": {"sha": "headsha42"},
                "html_url": "https://github.com/octocat/Hello-World/pull/42",
            },
            request=request,
        )

    gh_client = GitHubClient(
        token="ghp_mock", transport=httpx.MockTransport(gh_handler)
    )
    settings = Settings(
        database_path=str(db_path),
        checkpoint_path=str(chk_path),
        chroma_path=str(tmp_path / "test_chroma"),
    )
    guideline_store = GuidelineStore(persist_directory=str(tmp_path / "test_chroma"))
    service = ReviewerService(
        settings=settings,
        db_path=db_path,
        checkpoint_path=chk_path,
        model=FakeReviewerModel(),
        github_client=gh_client,
        guideline_store=guideline_store,
    )
    app = create_app(service=service, settings=settings)

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        # 1. Initiate review via full URL
        resp = await client.post(
            "/api/github/reviews",
            json={"pr_url": "https://github.com/octocat/Hello-World/pull/42"},
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["source_type"] == "github_pr"
        assert data["repository_id"] == "octocat/Hello-World"
        assert data["title"] == "Feature: Add greeting"
        review_id = data["id"]

        # 2. Verify review details
        detail_resp = await client.get(f"/api/reviews/{review_id}")
        assert detail_resp.status_code == 200
        assert detail_resp.json()["id"] == review_id

    await service.close()


@pytest.mark.asyncio
async def test_api_github_reviews_fields_payload(tmp_path: Path) -> None:
    db_path = tmp_path / "test_api_fields.db"
    chk_path = tmp_path / "test_chk_fields.db"

    def gh_handler(request: httpx.Request) -> httpx.Response:
        if request.headers.get("Accept") == "application/vnd.github.v3.diff":
            return httpx.Response(200, text=SAMPLE_DIFF, request=request)
        return httpx.Response(
            200,
            json={
                "title": "PR from fields",
                "head": {"sha": "sha1"},
                "html_url": "https://github.com/octocat/Hello-World/pull/7",
            },
            request=request,
        )

    gh_client = GitHubClient(
        token="ghp_mock", transport=httpx.MockTransport(gh_handler)
    )
    settings = Settings(
        database_path=str(db_path),
        checkpoint_path=str(chk_path),
        chroma_path=str(tmp_path / "test_chroma_fields"),
    )
    guideline_store = GuidelineStore(
        persist_directory=str(tmp_path / "test_chroma_fields")
    )
    service = ReviewerService(
        settings=settings,
        db_path=db_path,
        checkpoint_path=chk_path,
        model=FakeReviewerModel(),
        github_client=gh_client,
        guideline_store=guideline_store,
    )
    app = create_app(service=service, settings=settings)

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        resp = await client.post(
            "/api/github/reviews",
            json={"owner": "octocat", "repo": "Hello-World", "pull_number": 7},
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["title"] == "PR from fields"

    await service.close()


@pytest.mark.asyncio
async def test_api_github_reviews_error_mappings(tmp_path: Path) -> None:
    db_path = tmp_path / "test_api_err.db"
    chk_path = tmp_path / "test_chk_err.db"

    def gh_handler_404(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, text="Not Found", request=request)

    gh_client = GitHubClient(
        token="ghp_mock", transport=httpx.MockTransport(gh_handler_404)
    )
    settings = Settings(
        database_path=str(db_path),
        checkpoint_path=str(chk_path),
        chroma_path=str(tmp_path / "test_chroma_err"),
    )
    guideline_store = GuidelineStore(
        persist_directory=str(tmp_path / "test_chroma_err")
    )
    service = ReviewerService(
        settings=settings,
        db_path=db_path,
        checkpoint_path=chk_path,
        model=FakeReviewerModel(),
        github_client=gh_client,
        guideline_store=guideline_store,
    )
    app = create_app(service=service, settings=settings)

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        # Not found mapping
        resp = await client.post(
            "/api/github/reviews",
            json={"pr_url": "https://github.com/octocat/NonExistent/pull/404"},
        )
        assert resp.status_code == 404
        err_body = resp.json()
        assert err_body["code"] == "github_not_found"

        # Invalid payload (missing both url and owner/repo/pull_number) -> 422
        resp_422 = await client.post(
            "/api/github/reviews",
            json={"owner": "only-owner"},
        )
        assert resp_422.status_code == 422
        assert resp_422.json()["code"] == "validation_error"

    await service.close()


@pytest.mark.asyncio
async def test_ingest_diff_from_github_pr(tmp_path: Path) -> None:
    """Verify ingest_diff fetches diff from GitHubClient when raw_diff is initially empty."""
    db_file = tmp_path / "checkpoints.db"
    checkpointer_ctx = AsyncSqliteSaver.from_conn_string(str(db_file))
    checkpointer = await checkpointer_ctx.__aenter__()
    await checkpointer.setup()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.headers.get("Accept") == "application/vnd.github.v3.diff":
            return httpx.Response(200, text=SAMPLE_DIFF, request=request)
        return httpx.Response(404, request=request)

    client = GitHubClient(token="ghp_test", transport=httpx.MockTransport(handler))
    poster = GitHubReviewPoster(client=client)

    graph = compile_reviewer_graph(
        checkpointer=checkpointer,
        model=FakeReviewerModel(),
        github_client=client,
        github_poster=poster,
    )
    thread_id = "test-ingest-github-diff"
    config: RunnableConfig = {
        "configurable": {
            "thread_id": thread_id,
            "github_client": client,
            "github_poster": poster,
        }
    }

    # Pass raw_diff="" so ingest_diff triggers the fetch
    input_state: ReviewerState = {
        "review_id": thread_id,
        "repo_path_or_url": "https://github.com/octocat/Hello-World/pull/42",
        "source_type": "github_pr",
        "raw_diff": "",
    }
    interrupted = await graph.ainvoke(input_state, config=config)
    assert "__interrupt__" in interrupted
    assert "raw_diff" in interrupted
    assert "def greet" in interrupted["raw_diff"]
    assert len(interrupted["parsed_files"]) == 1

    await client.close()
    await checkpointer_ctx.__aexit__(None, None, None)


@pytest.mark.asyncio
async def test_ingest_diff_from_github_pr_failure(tmp_path: Path) -> None:
    """Verify ingest_diff handles GitHub client fetch errors gracefully."""
    db_file = tmp_path / "checkpoints.db"
    checkpointer_ctx = AsyncSqliteSaver.from_conn_string(str(db_file))
    checkpointer = await checkpointer_ctx.__aenter__()
    await checkpointer.setup()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="Internal Server Error", request=request)

    client = GitHubClient(token="ghp_test", transport=httpx.MockTransport(handler))
    poster = GitHubReviewPoster(client=client)

    graph = compile_reviewer_graph(
        checkpointer=checkpointer,
        model=FakeReviewerModel(),
        github_client=client,
        github_poster=poster,
    )
    thread_id = "test-ingest-github-fail"
    config: RunnableConfig = {
        "configurable": {
            "thread_id": thread_id,
            "github_client": client,
            "github_poster": poster,
        }
    }

    input_state: ReviewerState = {
        "review_id": thread_id,
        "repo_path_or_url": "https://github.com/octocat/Hello-World/pull/42",
        "source_type": "github_pr",
        "raw_diff": "",
    }
    result = await graph.ainvoke(input_state, config=config)
    assert result.get("error") is not None
    assert result["error"]["code"] == "github_fetch_failed"

    await client.close()
    await checkpointer_ctx.__aexit__(None, None, None)
