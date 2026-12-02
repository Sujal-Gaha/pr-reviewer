"""Comprehensive test suite for ReviewerModel protocol, FakeReviewerModel, and OllamaReviewerModel."""

import json

import httpx
import pytest

from pr_reviewer.diff.redactor import REDACTION_MARKER
from pr_reviewer.diff.schemas import FileDiff, Hunk, ReviewContext
from pr_reviewer.llm.fake import FakeReviewerModel
from pr_reviewer.llm.ollama import SPECIALIST_OUTPUT_SCHEMA, OllamaReviewerModel
from pr_reviewer.llm.prompts import (
    format_file_diff_for_prompt,
    split_file_diff_into_chunks,
)
from pr_reviewer.llm.protocol import ReviewerModel
from pr_reviewer.schemas.findings import (
    Finding,
    FindingCategory,
    FindingDraft,
    ReviewSummary,
    Severity,
    compute_fingerprint,
)


@pytest.fixture
def secret_file_diff() -> FileDiff:
    """FileDiff containing a scrubbed credential token."""
    return FileDiff(
        filename="src/api/auth.py",
        status="modified",
        additions=2,
        deletions=0,
        hunks=[
            Hunk(
                old_start=10,
                old_lines=2,
                new_start=10,
                new_lines=4,
                lines=[
                    " def get_token():",
                    f'+    token = "{REDACTION_MARKER}"',
                    "+    return token",
                    "     return None",
                ],
                enclosing_context="def get_token()",
            )
        ],
        modified_lines=[11, 12],
        modified_intervals=[(11, 12)],
    )


@pytest.fixture
def clean_file_diff() -> FileDiff:
    """FileDiff with normal code modifications."""
    return FileDiff(
        filename="src/math_ops.py",
        status="modified",
        additions=2,
        deletions=1,
        hunks=[
            Hunk(
                old_start=1,
                old_lines=3,
                new_start=1,
                new_lines=4,
                lines=[
                    " def calculate(x: int) -> int:",
                    "-    return x",
                    "+    # Calculate squared value",
                    "+    return x * x",
                ],
                enclosing_context="def calculate()",
            )
        ],
        modified_lines=[2, 3],
        modified_intervals=[(2, 3)],
    )


@pytest.fixture
def review_context() -> ReviewContext:
    """Sample review context."""
    return ReviewContext(
        repo_path_or_url="https://github.com/example/repo",
        pr_title="feat: add token authentication and squared calculation",
        pr_description="Enhance authentication flow and math operations.",
        guidelines=["All functions must have type annotations."],
    )


# ---------------------------------------------------------------------------
# 1. Protocol Conformance & Schema Unit Tests
# ---------------------------------------------------------------------------


def test_protocol_conformance() -> None:
    """Verify both FakeReviewerModel and OllamaReviewerModel satisfy ReviewerModel protocol."""
    fake_model = FakeReviewerModel()
    ollama_model = OllamaReviewerModel(base_url="http://localhost:11434", model="qwen2.5-coder:7b")

    assert isinstance(fake_model, ReviewerModel)
    assert isinstance(ollama_model, ReviewerModel)


def test_severity_ordering_and_comparison() -> None:
    """Verify Severity implements proper numeric ranking comparison."""
    assert Severity.CRITICAL > Severity.HIGH
    assert Severity.HIGH > Severity.MEDIUM
    assert Severity.MEDIUM > Severity.LOW
    assert Severity.LOW > Severity.INFO

    assert Severity.INFO < Severity.LOW
    assert Severity.LOW <= Severity.MEDIUM
    assert Severity.CRITICAL >= Severity.CRITICAL

    # Test sorting: descending order puts CRITICAL first
    unordered = [
        Severity.LOW,
        Severity.CRITICAL,
        Severity.MEDIUM,
        Severity.INFO,
        Severity.HIGH,
    ]
    ordered = sorted(unordered, reverse=True)
    assert ordered == [
        Severity.CRITICAL,
        Severity.HIGH,
        Severity.MEDIUM,
        Severity.LOW,
        Severity.INFO,
    ]


def test_finding_draft_and_persisted_finding() -> None:
    """Verify FindingDraft, auto-fingerprinting, and Finding creation."""
    draft = FindingDraft(
        category=FindingCategory.SECURITY,
        severity=Severity.HIGH,
        file_path="src/utils.py",
        line_start=15,
        line_end=18,
        title="SQL Injection Vector",
        description="Raw user query formatted into SQL string.",
        suggestion="Use parameterized statements.",
        code_snippet="cursor.execute(f'SELECT * FROM users WHERE id={user_id}')",
    )

    fingerprint = compute_fingerprint(
        category=draft.category,
        file_path=draft.file_path,
        line_start=draft.line_start,
        title=draft.title,
    )
    assert len(fingerprint) == 16

    finding = Finding.from_draft(
        draft=draft,
        review_id="rev-12345",
        file_id="file-67890",
        corroborated_by_tool="bandit",
    )

    assert finding.id is not None
    assert finding.review_id == "rev-12345"
    assert finding.file_id == "file-67890"
    assert finding.corroborated_by_tool == "bandit"
    assert finding.status == "open"
    assert finding.dedupe_fingerprint == fingerprint


def test_finding_draft_invalid_bounds() -> None:
    """Verify validation error when line_end is less than line_start."""
    with pytest.raises(ValueError, match="line_end .* cannot be less than line_start"):
        FindingDraft(
            category=FindingCategory.CORRECTNESS,
            severity=Severity.MEDIUM,
            file_path="foo.py",
            line_start=20,
            line_end=10,
            title="Invalid bounds",
            description="End line precedes start line.",
        )


# ---------------------------------------------------------------------------
# 2. FakeReviewerModel Behavior Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_fake_model_detects_redacted_secret(
    secret_file_diff: FileDiff,
    review_context: ReviewContext,
) -> None:
    """Verify FakeReviewerModel emits a CRITICAL security finding on [REDACTED_SECRET]."""
    model = FakeReviewerModel()

    findings = await model.review_specialist(
        category=FindingCategory.SECURITY,
        file_diff=secret_file_diff,
        context=review_context,
    )

    assert len(findings) == 1
    finding = findings[0]
    assert finding.category == FindingCategory.SECURITY
    assert finding.severity == Severity.CRITICAL
    assert finding.line_start == 11
    assert finding.title == "Hardcoded Secret Detected"
    assert "credential" in finding.description.lower()
    assert finding.suggestion is not None
    assert "environment" in finding.suggestion.lower()


@pytest.mark.asyncio
async def test_fake_model_clean_diff(
    clean_file_diff: FileDiff,
    review_context: ReviewContext,
) -> None:
    """Verify FakeReviewerModel returns no findings for clean code changes."""
    model = FakeReviewerModel()

    findings = await model.review_specialist(
        category=FindingCategory.SECURITY,
        file_diff=clean_file_diff,
        context=review_context,
    )
    assert len(findings) == 0


@pytest.mark.asyncio
async def test_fake_model_synthesize_report(
    secret_file_diff: FileDiff,
    review_context: ReviewContext,
) -> None:
    """Verify FakeReviewerModel synthesis computes score, risk, and category breakdown."""
    model = FakeReviewerModel()

    security_findings = await model.review_specialist(
        category=FindingCategory.SECURITY,
        file_diff=secret_file_diff,
        context=review_context,
    )

    summary = await model.synthesize_report(
        review_context=review_context,
        findings=security_findings,
    )

    assert isinstance(summary, ReviewSummary)
    assert summary.overall_risk == "critical"
    assert summary.score <= 70  # 100 - 30 for critical finding
    assert summary.category_breakdown["security"] == 1
    assert len(summary.key_recommendations) >= 1
    assert "Hardcoded Secret Detected" in summary.key_recommendations[0]


@pytest.mark.asyncio
async def test_fake_model_canned_overrides(
    clean_file_diff: FileDiff,
    review_context: ReviewContext,
) -> None:
    """Verify canned findings and canned summary override internal generation."""
    canned_draft = FindingDraft(
        category=FindingCategory.MAINTAINABILITY,
        severity=Severity.LOW,
        file_path="custom.py",
        line_start=5,
        line_end=5,
        title="Custom Canned Finding",
        description="Testing canned findings mechanism.",
    )
    canned_sum = ReviewSummary(
        overall_risk="low",
        score=99,
        executive_summary="All looking great.",
        key_recommendations=["Keep it up"],
        category_breakdown={"maintainability": 1},
    )

    model = FakeReviewerModel(
        canned_findings=[canned_draft],
        canned_summary=canned_sum,
    )

    findings = await model.review_specialist(
        category=FindingCategory.CORRECTNESS,
        file_diff=clean_file_diff,
        context=review_context,
    )
    assert len(findings) == 1
    assert findings[0].title == "Custom Canned Finding"

    summary = await model.synthesize_report(review_context=review_context, findings=findings)
    assert summary.score == 99
    assert summary.executive_summary == "All looking great."


# ---------------------------------------------------------------------------
# 3. OllamaReviewerModel Mocked HTTP Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ollama_model_successful_specialist_review(
    clean_file_diff: FileDiff,
    review_context: ReviewContext,
) -> None:
    """Verify OllamaReviewerModel successfully parses structured findings from JSON response."""
    expected_response_json = {
        "model": "qwen2.5-coder:7b",
        "message": {
            "role": "assistant",
            "content": json.dumps(
                {
                    "findings": [
                        {
                            "category": "correctness",
                            "severity": "medium",
                            "file_path": "src/math_ops.py",
                            "line_start": 3,
                            "line_end": 3,
                            "title": "Missing zero division check",
                            "description": "Possible arithmetic error under specific conditions.",
                            "suggestion": "Add validation guard before calculation.",
                            "code_snippet": "return x * x",
                        }
                    ]
                }
            ),
        },
        "done": True,
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/chat"
        req_data = json.loads(request.content)
        assert req_data["model"] == "qwen2.5-coder:7b"
        assert req_data["format"] == SPECIALIST_OUTPUT_SCHEMA
        assert req_data["options"]["num_ctx"] == 8192
        assert req_data["stream"] is True
        return httpx.Response(200, json=expected_response_json)

    transport = httpx.MockTransport(handler)
    async with OllamaReviewerModel(transport=transport) as model:
        findings = await model.review_specialist(
            category=FindingCategory.CORRECTNESS,
            file_diff=clean_file_diff,
            context=review_context,
        )

    assert len(findings) == 1
    assert findings[0].category == FindingCategory.CORRECTNESS
    assert findings[0].severity == Severity.MEDIUM
    assert findings[0].title == "Missing zero division check"


@pytest.mark.asyncio
async def test_ollama_model_markdown_code_fences_stripped(
    clean_file_diff: FileDiff,
    review_context: ReviewContext,
) -> None:
    """Verify OllamaReviewerModel strips ```json markdown fences if emitted by the LLM."""
    inner_json = json.dumps(
        {
            "findings": [
                {
                    "category": "maintainability",
                    "severity": "low",
                    "file_path": "src/math_ops.py",
                    "line_start": 2,
                    "line_end": 2,
                    "title": "Useless comment",
                    "description": "Comment restates code.",
                }
            ]
        }
    )
    fenced_content = f"```json\n{inner_json}\n```"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"message": {"role": "assistant", "content": fenced_content}},
        )

    transport = httpx.MockTransport(handler)
    async with OllamaReviewerModel(transport=transport) as model:
        findings = await model.review_specialist(
            category=FindingCategory.MAINTAINABILITY,
            file_diff=clean_file_diff,
            context=review_context,
        )

    assert len(findings) == 1
    assert findings[0].title == "Useless comment"


@pytest.mark.asyncio
async def test_ollama_model_retries_and_recovers_on_corrupted_first_response(
    clean_file_diff: FileDiff,
    review_context: ReviewContext,
) -> None:
    """Verify OllamaReviewerModel retries when receiving corrupted JSON and succeeds if subsequent attempt is valid."""
    attempt_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempt_count
        attempt_count += 1
        if attempt_count == 1:
            # Corrupted malformed JSON on first try
            return httpx.Response(
                200,
                json={"message": {"role": "assistant", "content": "not-valid-json"}},
            )
        # Valid JSON on second try
        valid_json = json.dumps(
            {
                "overall_risk": "low",
                "score": 95,
                "executive_summary": "Passed after retry.",
                "key_recommendations": [],
                "category_breakdown": {},
            }
        )
        return httpx.Response(200, json={"message": {"role": "assistant", "content": valid_json}})

    transport = httpx.MockTransport(handler)
    async with OllamaReviewerModel(max_retries=2, transport=transport) as model:
        summary = await model.synthesize_report(review_context=review_context, findings=[])

    assert attempt_count == 2
    assert summary.score == 95
    assert summary.executive_summary == "Passed after retry."


def test_format_file_diff_for_prompt_uses_compact_line_ranges() -> None:
    """Verify large modified_lines lists render as compact ranges rather than enumerating every line."""
    large_diff = FileDiff(
        filename="frontend/src/features/instances/ConnectServerView.tsx",
        status="added",
        additions=637,
        deletions=0,
        hunks=[
            Hunk(
                old_start=0,
                old_lines=0,
                new_start=1,
                new_lines=637,
                lines=[f"+const line{i} = {i};" for i in range(1, 638)],
            )
        ],
        modified_lines=list(range(1, 638)),
        modified_intervals=[(1, 637)],
    )

    formatted = format_file_diff_for_prompt(large_diff)
    assert "Modified line ranges in new file: 1-637" in formatted
    assert "[1, 2, 3" not in formatted


@pytest.mark.asyncio
async def test_ollama_model_chunks_large_single_hunk_diff(
    review_context: ReviewContext,
) -> None:
    """Verify oversized single-hunk diffs are split into bounded chunks and findings aggregated."""
    lines = [f"+export const item{i} = '{'x' * 60}';" for i in range(1, 201)]
    large_diff = FileDiff(
        filename="frontend/src/features/instances/ConnectServerView.tsx",
        status="added",
        additions=200,
        deletions=0,
        hunks=[
            Hunk(
                old_start=0,
                old_lines=0,
                new_start=1,
                new_lines=200,
                lines=lines,
            )
        ],
        modified_lines=list(range(1, 201)),
        modified_intervals=[(1, 200)],
    )

    chunks = split_file_diff_into_chunks(large_diff, max_diff_chars=4000)
    assert len(chunks) >= 3
    assert chunks[0].hunks[0].new_start == 1
    assert chunks[1].hunks[0].new_start == chunks[0].hunks[0].new_lines + 1
    assert sum(c.additions for c in chunks) == 200

    chunk_requests = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal chunk_requests
        chunk_requests += 1
        req_data = json.loads(request.content)
        user_msg = req_data["messages"][-1]["content"]
        assert len(user_msg) < 7000
        if chunk_requests == 2:
            return httpx.Response(
                200,
                json={
                    "message": {
                        "role": "assistant",
                        "content": json.dumps(
                            {
                                "findings": [
                                    {
                                        "category": "security",
                                        "severity": "medium",
                                        "file_path": large_diff.filename,
                                        "line_start": 70,
                                        "line_end": 70,
                                        "title": "Unsafe innerHTML usage",
                                        "description": "Potential XSS risk.",
                                    }
                                ]
                            }
                        ),
                    }
                },
            )
        return httpx.Response(
            200,
            json={"message": {"role": "assistant", "content": json.dumps({"findings": []})}},
        )

    transport = httpx.MockTransport(handler)
    async with OllamaReviewerModel(max_diff_chars=4000, transport=transport) as model:
        findings = await model.review_specialist(
            category=FindingCategory.SECURITY,
            file_diff=large_diff,
            context=review_context,
        )

    assert chunk_requests == len(chunks)
    assert len(findings) == 1
    assert findings[0].title == "Unsafe innerHTML usage"
    assert findings[0].line_start == 70


@pytest.mark.asyncio
async def test_ollama_model_corrective_retry_and_400_format_fallback(
    clean_file_diff: FileDiff,
    review_context: ReviewContext,
) -> None:
    """Verify corrective retry messages on off-schema JSON and fallback when schema format returns 400."""
    call_formats: list[object] = []
    attempt = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempt
        req_data = json.loads(request.content)
        call_formats.append(req_data["format"])
        if isinstance(req_data["format"], dict):
            return httpx.Response(400, text="unsupported format schema")

        attempt += 1
        if attempt == 1:
            return httpx.Response(
                200,
                json={
                    "message": {
                        "role": "assistant",
                        "content": json.dumps({"component": "ConnectServerView"}),
                    }
                },
            )
        # Second attempt must include corrective feedback referencing the validation failure
        assert any("failed JSON schema validation" in msg["content"] for msg in req_data["messages"])
        return httpx.Response(
            200,
            json={"message": {"role": "assistant", "content": json.dumps({"findings": []})}},
        )

    transport = httpx.MockTransport(handler)
    async with OllamaReviewerModel(max_retries=2, transport=transport) as model:
        findings = await model.review_specialist(
            category=FindingCategory.SECURITY,
            file_diff=clean_file_diff,
            context=review_context,
        )

    assert findings == []
    assert isinstance(call_formats[0], dict)
    assert call_formats[1:] == ["json", "json"]


@pytest.mark.asyncio
async def test_ollama_model_streams_ndjson_and_serializes_requests(
    clean_file_diff: FileDiff,
    review_context: ReviewContext,
) -> None:
    """Verify OllamaReviewerModel accumulates NDJSON streams and serializes concurrent calls."""
    import asyncio

    active_calls = 0
    max_observed_concurrency = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal active_calls, max_observed_concurrency
        active_calls += 1
        max_observed_concurrency = max(max_observed_concurrency, active_calls)
        await asyncio.sleep(0.02)
        active_calls -= 1
        ndjson = "\n".join(
            [
                json.dumps({"message": {"role": "assistant", "content": '{"find'}, "done": False}),
                json.dumps({"message": {"role": "assistant", "content": 'ings": []}'}, "done": True}),
            ]
        )
        return httpx.Response(200, content=ndjson.encode("utf-8"))

    transport = httpx.MockTransport(handler)
    async with OllamaReviewerModel(max_concurrency=1, transport=transport) as model:
        results = await asyncio.gather(
            model.review_specialist(FindingCategory.CORRECTNESS, clean_file_diff, review_context),
            model.review_specialist(FindingCategory.SECURITY, clean_file_diff, review_context),
            model.review_specialist(FindingCategory.MAINTAINABILITY, clean_file_diff, review_context),
        )

    assert list(results) == [[], [], []]
    assert max_observed_concurrency == 1
