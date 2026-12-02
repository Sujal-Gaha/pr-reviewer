"""Production Ollama Reviewer Model implementation with retries, timeouts, and structured JSON parsing."""

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, Field, ValidationError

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
    ReviewSummary,
)

logger = logging.getLogger(__name__)

T = TypeVar("T")


class SpecialistOutputContainer(BaseModel):
    """Container schema for structured list of specialist findings."""

    findings: list[FindingDraft] = Field(default_factory=list)


SPECIALIST_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "category": {
                        "type": "string",
                        "enum": ["correctness", "security", "maintainability"],
                    },
                    "severity": {
                        "type": "string",
                        "enum": ["critical", "high", "medium", "low", "info"],
                    },
                    "file_path": {"type": "string"},
                    "line_start": {"type": "integer"},
                    "line_end": {"type": "integer"},
                    "title": {"type": "string"},
                    "description": {"type": "string"},
                    "suggestion": {"type": "string"},
                    "code_snippet": {"type": "string"},
                },
                "required": [
                    "category",
                    "severity",
                    "file_path",
                    "line_start",
                    "line_end",
                    "title",
                    "description",
                ],
            },
        }
    },
    "required": ["findings"],
}

SYNTHESIS_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "overall_risk": {
            "type": "string",
            "enum": ["low", "medium", "high", "critical"],
        },
        "score": {"type": "integer"},
        "executive_summary": {"type": "string"},
        "key_recommendations": {
            "type": "array",
            "items": {"type": "string"},
        },
        "category_breakdown": {
            "type": "object",
            "properties": {
                "correctness": {"type": "integer"},
                "security": {"type": "integer"},
                "maintainability": {"type": "integer"},
            },
        },
    },
    "required": [
        "overall_risk",
        "score",
        "executive_summary",
        "key_recommendations",
        "category_breakdown",
    ],
}


def clean_markdown_fences(content: str) -> str:
    """Strip markdown code fence blocks if returned by the LLM."""
    stripped = content.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        # Remove opening fence (```json or ```)
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        # Remove closing fence
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        stripped = "\n".join(lines).strip()
    return stripped


def _parse_json_payload(raw_content: str) -> Any:
    """Parse JSON from LLM output, stripping fences or surrounding prose if present."""
    cleaned = clean_markdown_fences(raw_content)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError as exc:
        first_brace = cleaned.find("{")
        last_brace = cleaned.rfind("}")
        if first_brace != -1 and last_brace > first_brace:
            candidate = cleaned[first_brace : last_brace + 1]
            try:
                return json.loads(candidate)
            except json.JSONDecodeError:
                pass
        raise ValueError(f"Malformed JSON from LLM: {exc}") from exc


def _normalize_finding_item(item: Any, default_category: FindingCategory, default_file_path: str) -> Any:
    """Normalize minor non-semantic LLM omissions before Pydantic validation."""
    if not isinstance(item, dict):
        return item
    normalized = dict(item)
    if not normalized.get("category"):
        normalized["category"] = default_category.value
    elif isinstance(normalized["category"], str):
        normalized["category"] = normalized["category"].strip().lower()
    if isinstance(normalized.get("severity"), str):
        normalized["severity"] = normalized["severity"].strip().lower()
    if not normalized.get("file_path"):
        normalized["file_path"] = default_file_path
    line_start = normalized.get("line_start")
    line_end = normalized.get("line_end")
    if isinstance(line_start, int) and (
        line_end is None or (isinstance(line_end, int) and line_end == 0 and line_start > 0)
    ):
        normalized["line_end"] = line_start
    return normalized


class OllamaReviewerModel:
    """Production implementation of ReviewerModel protocol backed by Ollama REST API."""

    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        timeout_seconds: float | None = None,
        max_retries: int | None = None,
        num_ctx: int | None = None,
        max_diff_chars: int = DEFAULT_MAX_DIFF_CHARS,
        max_concurrency: int = 1,
        client: httpx.AsyncClient | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        settings = get_settings()
        self.base_url = (base_url or settings.ollama_base_url).rstrip("/")
        self.model = model or settings.ollama_model
        self.timeout_seconds = timeout_seconds if timeout_seconds is not None else settings.llm_timeout_seconds
        self.max_retries = max_retries if max_retries is not None else settings.llm_max_retries
        self.num_ctx = num_ctx if num_ctx is not None else settings.llm_num_ctx
        self.max_diff_chars = max_diff_chars
        self._request_semaphore = asyncio.Semaphore(max(1, max_concurrency))

        self._external_client = client is not None
        if client is not None:
            self._client = client
        else:
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                timeout=self.timeout_seconds,
                transport=transport,
            )

    async def aclose(self) -> None:
        """Close underlying HTTP client if internally managed."""
        if not self._external_client:
            await self._client.aclose()

    async def __aenter__(self) -> "OllamaReviewerModel":
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        await self.aclose()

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
            messages = build_specialist_messages(category=category, file_diff=chunk, context=context)

            async def _invoke_and_parse(raw_content: str, current_chunk: FileDiff = chunk) -> list[FindingDraft]:
                parsed_json = _parse_json_payload(raw_content)

                if isinstance(parsed_json, dict) and "findings" in parsed_json:
                    raw_items = parsed_json["findings"]
                    if not isinstance(raw_items, list):
                        raise ValueError(f"Expected 'findings' to be a list, got {type(raw_items).__name__}")
                    normalized_items = [
                        _normalize_finding_item(item, category, current_chunk.filename) for item in raw_items
                    ]
                    container = SpecialistOutputContainer.model_validate({"findings": normalized_items})
                    return container.findings
                elif isinstance(parsed_json, list):
                    return [
                        FindingDraft.model_validate(_normalize_finding_item(item, category, current_chunk.filename))
                        for item in parsed_json
                    ]
                elif isinstance(parsed_json, dict):
                    # Check if it returned a single finding object by mistake
                    try:
                        single = FindingDraft.model_validate(
                            _normalize_finding_item(parsed_json, category, current_chunk.filename)
                        )
                        return [single]
                    except ValidationError as val_err:
                        raise ValueError(
                            f"Expected dict with 'findings' key, got: {list(parsed_json.keys())}"
                        ) from val_err
                else:
                    raise ValueError(f"Unexpected JSON type for findings: {type(parsed_json).__name__}")

            chunk_findings = await self._call_ollama_with_retries(
                messages=messages,
                parser_fn=_invoke_and_parse,
                response_format=SPECIALIST_OUTPUT_SCHEMA,
                schema_hint=(
                    '{"findings": [{"category": "...", "severity": "...", "file_path": "...", '
                    '"line_start": 1, "line_end": 1, "title": "...", "description": "..."}]}'
                ),
            )
            for draft in chunk_findings:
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

        async def _invoke_and_parse(raw_content: str) -> ReviewSummary:
            parsed_json = _parse_json_payload(raw_content)

            if not isinstance(parsed_json, dict):
                raise ValueError(f"Expected JSON object for ReviewSummary, got {type(parsed_json).__name__}")

            return ReviewSummary.model_validate(parsed_json)

        return await self._call_ollama_with_retries(
            messages=messages,
            parser_fn=_invoke_and_parse,
            response_format=SYNTHESIS_OUTPUT_SCHEMA,
            schema_hint=(
                '{"overall_risk": "low|medium|high|critical", "score": 0-100, '
                '"executive_summary": "...", "key_recommendations": ["..."], '
                '"category_breakdown": {"correctness": 0, "security": 0, "maintainability": 0}}'
            ),
        )

    async def _call_ollama_with_retries(
        self,
        messages: list[dict[str, str]],
        parser_fn: Callable[[str], Awaitable[T]],
        response_format: str | dict[str, Any] = "json",
        schema_hint: str = '{"findings": []}',
    ) -> T:
        """Send chat request to Ollama with structured output enforcement and corrective retries."""
        endpoint = f"{self.base_url}/api/chat"
        active_format: str | dict[str, Any] = response_format
        schema_fallback_used = False

        last_parse_error: Exception | None = None
        last_raw_content = ""
        total_attempts = self.max_retries + 1

        for attempt in range(1, total_attempts + 1):
            attempt_messages = list(messages)
            if attempt > 1 and last_parse_error is not None:
                if last_raw_content:
                    attempt_messages.append({"role": "assistant", "content": last_raw_content[:2000]})
                attempt_messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"Your previous response failed JSON schema validation ({last_parse_error}). "
                            f"Return ONLY a valid JSON object matching this exact structure: {schema_hint}"
                        ),
                    }
                )

            payload: dict[str, Any] = {
                "model": self.model,
                "messages": attempt_messages,
                "format": active_format,
                "stream": True,
                "options": {
                    "temperature": 0.1,
                    "num_ctx": self.num_ctx,
                    "num_predict": 1536,
                },
            }

            raw_content = ""
            parse_stream_error: Exception | None = None

            async with self._request_semaphore:
                while True:
                    content_parts: list[str] = []
                    stream_deadline = time.monotonic() + max(self.timeout_seconds * 3.0, 180.0)
                    try:
                        async with self._client.stream(
                            "POST",
                            endpoint,
                            json=payload,
                            timeout=self.timeout_seconds,
                        ) as response:
                            if (
                                response.status_code == 400
                                and isinstance(active_format, dict)
                                and not schema_fallback_used
                            ):
                                err_body = (await response.aread()).decode("utf-8", errors="replace")
                                logger.warning(
                                    "Ollama rejected JSON schema format (HTTP 400); falling back to format='json': %s",
                                    err_body,
                                )
                                active_format = "json"
                                payload["format"] = "json"
                                schema_fallback_used = True
                                continue

                            if response.status_code != 200:
                                err_body = (await response.aread()).decode("utf-8", errors="replace")
                                raise LLMUnavailableError(f"Ollama returned HTTP {response.status_code}: {err_body}")

                            try:
                                async for line in response.aiter_lines():
                                    if time.monotonic() > stream_deadline:
                                        raise TimeoutError(f"Streaming response exceeded overall limit at {endpoint}")
                                    stripped_line = line.strip()
                                    if not stripped_line:
                                        continue
                                    chunk_data = json.loads(stripped_line)
                                    chunk_text = chunk_data.get("message", {}).get("content", "")
                                    if chunk_text:
                                        content_parts.append(chunk_text)
                            except TimeoutError as exc:
                                raise LLMUnavailableError(
                                    f"LLM request timed out after {self.timeout_seconds}s at {endpoint}"
                                ) from exc
                            except Exception as exc:
                                parse_stream_error = exc
                    except httpx.TimeoutException as exc:
                        raise LLMUnavailableError(
                            f"LLM request timed out after {self.timeout_seconds}s at {endpoint}"
                        ) from exc
                    except (httpx.ConnectError, httpx.NetworkError) as exc:
                        raise LLMUnavailableError(f"Ollama service unavailable at {self.base_url}: {exc}") from exc
                    except httpx.HTTPError as exc:
                        raise LLMUnavailableError(f"HTTP error communicating with Ollama: {exc}") from exc
                    break

            if parse_stream_error is not None:
                last_parse_error = parse_stream_error
                last_raw_content = ""
                logger.warning(
                    "Ollama response parsing failed on attempt %d/%d: %s",
                    attempt,
                    total_attempts,
                    parse_stream_error,
                )
                continue

            raw_content = "".join(content_parts)
            if not raw_content:
                last_parse_error = ValueError("Ollama response contained empty message content")
                last_raw_content = ""
                logger.warning(
                    "Ollama response parsing failed on attempt %d/%d: %s",
                    attempt,
                    total_attempts,
                    last_parse_error,
                )
                continue
            last_raw_content = raw_content

            try:
                parsed_result = await parser_fn(raw_content)
                return parsed_result
            except (ValueError, ValidationError) as exc:
                last_parse_error = exc
                logger.warning(
                    "LLM schema validation failed on attempt %d/%d: %s",
                    attempt,
                    total_attempts,
                    exc,
                )
                continue

        # All retries exhausted
        raise LLMOutputError(f"Failed to obtain valid LLM output after {total_attempts} attempts: {last_parse_error}")
