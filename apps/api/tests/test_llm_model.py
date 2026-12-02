"""Comprehensive test suite for ReviewerModel protocol, FakeReviewerModel, and OllamaReviewerModel."""

import asyncio
import json

import pytest
from langchain_ollama import ChatOllama
from scripted_chat import ScriptedChatModel

from pr_reviewer.diff.redactor import REDACTION_MARKER
from pr_reviewer.diff.schemas import FileDiff, Hunk, ReviewContext
from pr_reviewer.llm.fake import FakeReviewerModel
from pr_reviewer.llm.ollama import OllamaReviewerModel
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
# 3. OllamaReviewerModel Tests (scripted chat model, no live LLM)
# ---------------------------------------------------------------------------


def test_default_chat_is_configured_chat_ollama() -> None:
    """Verify the default chat model is a ChatOllama carrying the configured generation settings."""
    model = OllamaReviewerModel(base_url="http://localhost:11434/", model="qwen2.5-coder:7b", num_ctx=8192)

    chat = model._chat
    assert isinstance(chat, ChatOllama)
    assert chat.model == "qwen2.5-coder:7b"
    assert chat.base_url == "http://localhost:11434"
    assert chat.num_ctx == 8192
    assert chat.num_predict == 1536
    assert chat.temperature == 0.1


@pytest.mark.asyncio
async def test_ollama_model_successful_specialist_review(
    clean_file_diff: FileDiff,
    review_context: ReviewContext,
) -> None:
    """Verify OllamaReviewerModel turns structured model output into finding drafts."""
    response = json.dumps(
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
    )
    chat = ScriptedChatModel(messages=iter([]), script=[response])
    model = OllamaReviewerModel(chat=chat)

    findings = await model.review_specialist(
        category=FindingCategory.CORRECTNESS,
        file_diff=clean_file_diff,
        context=review_context,
    )

    assert len(chat.calls) == 1
    assert [message.type for message in chat.calls[0]] == ["system", "human"]
    assert len(findings) == 1
    assert findings[0].category == FindingCategory.CORRECTNESS
    assert findings[0].severity == Severity.MEDIUM
    assert findings[0].title == "Missing zero division check"


@pytest.mark.asyncio
async def test_ollama_model_normalizes_lenient_model_output(
    clean_file_diff: FileDiff,
    review_context: ReviewContext,
) -> None:
    """Verify casing drift, a missing category/file_path and a zero end line are repaired from the context."""
    response = json.dumps(
        {
            "findings": [
                {
                    "severity": " HIGH ",
                    "line_start": 7,
                    "line_end": 0,
                    "title": "Unchecked input",
                    "description": "Input reaches the query unvalidated.",
                }
            ]
        }
    )
    model = OllamaReviewerModel(chat=ScriptedChatModel(messages=iter([]), script=[response]))

    findings = await model.review_specialist(
        category=FindingCategory.SECURITY,
        file_diff=clean_file_diff,
        context=review_context,
    )

    assert len(findings) == 1
    assert findings[0].category == FindingCategory.SECURITY
    assert findings[0].severity == Severity.HIGH
    assert findings[0].file_path == clean_file_diff.filename
    assert (findings[0].line_start, findings[0].line_end) == (7, 7)


@pytest.mark.asyncio
async def test_ollama_model_retries_with_corrective_feedback_and_recovers(
    clean_file_diff: FileDiff,
    review_context: ReviewContext,
) -> None:
    """Verify a malformed first response is retried with the bad output and the error fed back to the model."""
    valid_json = json.dumps(
        {
            "overall_risk": "low",
            "score": 95,
            "executive_summary": "Passed after retry.",
            "key_recommendations": [],
            "category_breakdown": {},
        }
    )
    chat = ScriptedChatModel(messages=iter([]), script=["not-valid-json", valid_json])
    model = OllamaReviewerModel(max_retries=2, chat=chat)

    summary = await model.synthesize_report(review_context=review_context, findings=[])

    assert len(chat.calls) == 2
    first_call, retry_call = chat.calls
    assert len(retry_call) == len(first_call) + 2
    assert retry_call[-2].type == "ai"
    assert retry_call[-2].content == "not-valid-json"
    assert "failed schema validation" in str(retry_call[-1].content)
    assert summary.score == 95
    assert summary.executive_summary == "Passed after retry."


@pytest.mark.asyncio
async def test_ollama_model_retries_when_finding_fails_draft_validation(
    clean_file_diff: FileDiff,
    review_context: ReviewContext,
) -> None:
    """Verify output that parses but cannot become a FindingDraft (end line before start) is retried."""
    bad = json.dumps(
        {
            "findings": [
                {
                    "category": "correctness",
                    "severity": "low",
                    "line_start": 10,
                    "line_end": 3,
                    "title": "Backwards range",
                    "description": "End line precedes start line.",
                }
            ]
        }
    )
    chat = ScriptedChatModel(messages=iter([]), script=[bad, json.dumps({"findings": []})])
    model = OllamaReviewerModel(max_retries=1, chat=chat)

    findings = await model.review_specialist(
        category=FindingCategory.CORRECTNESS,
        file_diff=clean_file_diff,
        context=review_context,
    )

    assert findings == []
    assert len(chat.calls) == 2
    assert "failed schema validation" in str(chat.calls[1][-1].content)


@pytest.mark.asyncio
async def test_ollama_model_rejects_synthesis_missing_risk_and_score(
    review_context: ReviewContext,
) -> None:
    """Verify an omitted risk/score is retried, never defaulted to a clean 'low risk, 100' review."""
    incomplete = json.dumps(
        {
            "executive_summary": "Critical hardcoded secret found.",
            "key_recommendations": ["Rotate the secret."],
            "category_breakdown": {"security": 1},
        }
    )
    complete = json.dumps(
        {
            "overall_risk": "critical",
            "score": 20,
            "executive_summary": "Critical hardcoded secret found.",
            "key_recommendations": ["Rotate the secret."],
            "category_breakdown": {"security": 1},
        }
    )
    chat = ScriptedChatModel(messages=iter([]), script=[incomplete, complete])
    model = OllamaReviewerModel(max_retries=1, chat=chat)

    summary = await model.synthesize_report(review_context=review_context, findings=[])

    assert len(chat.calls) == 2
    assert summary.overall_risk == "critical"
    assert summary.score == 20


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

    finding_json = json.dumps(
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
    )
    script = [json.dumps({"findings": []})] * len(chunks)
    script[1] = finding_json
    chat = ScriptedChatModel(messages=iter([]), script=script)
    model = OllamaReviewerModel(max_diff_chars=4000, chat=chat)

    findings = await model.review_specialist(
        category=FindingCategory.SECURITY,
        file_diff=large_diff,
        context=review_context,
    )

    assert len(chat.calls) == len(chunks)
    assert all(len(str(call[-1].content)) < 7000 for call in chat.calls)
    assert len(findings) == 1
    assert findings[0].title == "Unsafe innerHTML usage"
    assert findings[0].line_start == 70


@pytest.mark.asyncio
async def test_ollama_model_serializes_requests_by_default(
    clean_file_diff: FileDiff,
    review_context: ReviewContext,
) -> None:
    """Verify max_concurrency=1 keeps concurrent specialist calls from overlapping on the chat model."""
    chat = ScriptedChatModel(messages=iter([]), script=[json.dumps({"findings": []})] * 3, delay=0.02)
    model = OllamaReviewerModel(max_concurrency=1, chat=chat)

    results = await asyncio.gather(
        model.review_specialist(FindingCategory.CORRECTNESS, clean_file_diff, review_context),
        model.review_specialist(FindingCategory.SECURITY, clean_file_diff, review_context),
        model.review_specialist(FindingCategory.MAINTAINABILITY, clean_file_diff, review_context),
    )

    assert list(results) == [[], [], []]
    assert chat.max_active == 1


@pytest.mark.asyncio
async def test_ollama_model_allows_configured_concurrency(
    clean_file_diff: FileDiff,
    review_context: ReviewContext,
) -> None:
    """Verify raising max_concurrency lets specialist calls run in parallel."""
    chat = ScriptedChatModel(messages=iter([]), script=[json.dumps({"findings": []})] * 3, delay=0.02)
    model = OllamaReviewerModel(max_concurrency=3, chat=chat)

    await asyncio.gather(
        model.review_specialist(FindingCategory.CORRECTNESS, clean_file_diff, review_context),
        model.review_specialist(FindingCategory.SECURITY, clean_file_diff, review_context),
        model.review_specialist(FindingCategory.MAINTAINABILITY, clean_file_diff, review_context),
    )

    assert chat.max_active > 1
