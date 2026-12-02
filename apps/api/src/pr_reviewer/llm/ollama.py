"""Ollama ReviewerModel built on LangChain's ChatOllama with schema-constrained structured output."""

import asyncio
import logging
from collections.abc import Callable
from typing import Any, cast

import httpx
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, convert_to_messages
from langchain_ollama import ChatOllama
from ollama import ResponseError
from pydantic import BaseModel, Field, ValidationError, field_validator

from pr_reviewer.config import get_settings
from pr_reviewer.diff.schemas import FileDiff, ReviewContext
from pr_reviewer.errors import LLMOutputError, LLMUnavailableError
from pr_reviewer.llm.prompts import (
    DEFAULT_MAX_DIFF_CHARS,
    build_specialist_messages,
    build_synthesis_messages,
    split_file_diff_into_chunks,
)
from pr_reviewer.schemas.findings import (
    FindingCategory,
    FindingDraft,
    OverallRisk,
    ReviewSummary,
    Severity,
)

logger = logging.getLogger(__name__)

MAX_OUTPUT_TOKENS = 1536
MAX_ECHOED_OUTPUT_CHARS = 2000
_CONNECTION_ERRORS = (httpx.TransportError, ConnectionError, TimeoutError, ResponseError)


class RawFinding(BaseModel):
    """Lenient shape of one model-emitted finding; gaps are filled from the review context."""

    category: FindingCategory | None = None
    severity: Severity
    file_path: str | None = None
    line_start: int = Field(ge=0)
    line_end: int | None = Field(default=None, ge=0)
    title: str
    description: str
    suggestion: str | None = None
    code_snippet: str | None = None

    @field_validator("category", "severity", mode="before")
    @classmethod
    def _normalize_enum_text(cls, value: Any) -> Any:
        """Accept casing and whitespace drift from the model; an empty string counts as missing."""
        if isinstance(value, str):
            return value.strip().lower() or None
        return value

    def to_draft(self, default_category: FindingCategory, default_file_path: str) -> FindingDraft:
        return FindingDraft(
            category=self.category or default_category,
            severity=self.severity,
            file_path=self.file_path or default_file_path,
            line_start=self.line_start,
            # A missing or zero end line collapses to the start line (0 stays a file-level finding).
            line_end=self.line_end or self.line_start,
            title=self.title,
            description=self.description,
            suggestion=self.suggestion,
            code_snippet=self.code_snippet,
        )


class SpecialistOutput(BaseModel):
    """Structured output schema for one specialist review call."""

    findings: list[RawFinding] = Field(default_factory=list)


class SynthesisOutput(BaseModel):
    """Structured output schema for report synthesis.

    Every field is required. ReviewSummary gives most fields defaults (low risk, score 100), and a schema derived
    from it would let the model omit them and silently report a clean review.
    """

    overall_risk: OverallRisk
    score: int = Field(ge=0, le=100)
    executive_summary: str
    key_recommendations: list[str]
    category_breakdown: dict[str, int]

    def to_summary(self) -> ReviewSummary:
        return ReviewSummary(**self.model_dump())


class OllamaReviewerModel:
    """Production ReviewerModel backed by a LangChain chat model (ChatOllama by default).

    Structured output is requested with `with_structured_output(..., method="json_schema")`, so the Pydantic
    models are the schema. Output that fails validation is retried with the bad output and error fed back.
    """

    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        timeout_seconds: float | None = None,
        max_retries: int | None = None,
        num_ctx: int | None = None,
        max_diff_chars: int = DEFAULT_MAX_DIFF_CHARS,
        max_concurrency: int = 1,
        chat: BaseChatModel | None = None,
    ) -> None:
        settings = get_settings()
        self.base_url = (base_url or settings.ollama_base_url).rstrip("/")
        self.model = model or settings.ollama_model
        self.timeout_seconds = timeout_seconds if timeout_seconds is not None else settings.llm_timeout_seconds
        self.max_retries = max_retries if max_retries is not None else settings.llm_max_retries
        self.num_ctx = num_ctx if num_ctx is not None else settings.llm_num_ctx
        self.max_diff_chars = max_diff_chars
        self._request_semaphore = asyncio.Semaphore(max(1, max_concurrency))
        self._chat: BaseChatModel = chat or ChatOllama(
            model=self.model,
            base_url=self.base_url,
            temperature=0.1,
            num_ctx=self.num_ctx,
            num_predict=MAX_OUTPUT_TOKENS,
            client_kwargs={"timeout": self.timeout_seconds},
        )

    async def review_specialist(
        self,
        category: FindingCategory,
        file_diff: FileDiff,
        context: ReviewContext,
    ) -> list[FindingDraft]:
        """Perform targeted review on a single changed file (chunked if large) for a specialty."""
        chunks = split_file_diff_into_chunks(file_diff, max_diff_chars=self.max_diff_chars)
        all_findings: list[FindingDraft] = []
        seen_keys: set[tuple[str, str, int, int, str]] = set()

        for chunk in chunks:
            for draft in await self._review_chunk(category, chunk, context):
                key = (
                    draft.category.value,
                    draft.file_path,
                    draft.line_start,
                    draft.line_end,
                    draft.title.strip().lower(),
                )
                if key not in seen_keys:
                    seen_keys.add(key)
                    all_findings.append(draft)

        return all_findings

    async def synthesize_report(
        self,
        review_context: ReviewContext,
        findings: list[FindingDraft],
    ) -> ReviewSummary:
        """Synthesize overall executive summary, score, and key recommendations."""
        messages = build_synthesis_messages(context=review_context, findings=findings)
        return await self._structured(SynthesisOutput, messages, build=SynthesisOutput.to_summary)

    async def _review_chunk(
        self,
        category: FindingCategory,
        chunk: FileDiff,
        context: ReviewContext,
    ) -> list[FindingDraft]:
        messages = build_specialist_messages(category=category, file_diff=chunk, context=context)

        def build(output: SpecialistOutput) -> list[FindingDraft]:
            return [raw.to_draft(category, chunk.filename) for raw in output.findings]

        return await self._structured(SpecialistOutput, messages, build=build)

    async def _structured[T: BaseModel, R](
        self,
        schema: type[T],
        messages: list[dict[str, str]],
        build: Callable[[T], R],
    ) -> R:
        """Invoke the chat model for `schema`, retrying with corrective feedback on invalid output."""
        runnable = self._chat.with_structured_output(schema, method="json_schema", include_raw=True)
        base_messages: list[BaseMessage] = convert_to_messages(messages)
        conversation = base_messages
        last_error: Exception | None = None
        total_attempts = self.max_retries + 1

        for attempt in range(1, total_attempts + 1):
            try:
                async with self._request_semaphore:
                    # include_raw=True always yields {"raw", "parsed", "parsing_error"}.
                    result = cast(dict[str, Any], await runnable.ainvoke(conversation))
            except _CONNECTION_ERRORS as exc:
                raise self._unavailable(exc) from exc

            error: Exception | None = result.get("parsing_error")
            parsed = result.get("parsed")
            if error is None and parsed is not None:
                try:
                    return build(parsed)
                except (ValidationError, ValueError) as exc:
                    error = exc
            elif error is None:
                error = ValueError("model returned no structured content")

            last_error = error
            logger.warning("LLM output failed validation on attempt %d/%d: %s", attempt, total_attempts, error)
            raw_text = str(result["raw"].text)[:MAX_ECHOED_OUTPUT_CHARS] if result.get("raw") else ""
            conversation = [
                *base_messages,
                *([AIMessage(content=raw_text)] if raw_text else []),
                HumanMessage(
                    content=(
                        f"Your previous response failed schema validation ({error}). "
                        "Return ONLY a JSON object that matches the required schema."
                    )
                ),
            ]

        raise LLMOutputError(f"Failed to obtain valid LLM output after {total_attempts} attempts: {last_error}")

    def _unavailable(self, exc: Exception) -> LLMUnavailableError:
        if isinstance(exc, httpx.TimeoutException | TimeoutError):
            return LLMUnavailableError(f"LLM request timed out after {self.timeout_seconds}s at {self.base_url}")
        if isinstance(exc, ResponseError):
            return LLMUnavailableError(f"Ollama returned HTTP {exc.status_code}: {exc.error}")
        return LLMUnavailableError(f"Ollama service unavailable at {self.base_url}: {exc}")
