"""Production Ollama Reviewer Model implementation with retries, timeouts, and structured JSON parsing."""

import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, Field, ValidationError

from pr_reviewer.config import get_settings
from pr_reviewer.diff.schemas import FileDiff, ReviewContext
from pr_reviewer.errors import LLMOutputError, LLMUnavailableError
from pr_reviewer.llm.prompts import build_specialist_messages, build_synthesis_messages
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


class OllamaReviewerModel:
    """Production implementation of ReviewerModel protocol backed by Ollama REST API."""

    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        timeout_seconds: float | None = None,
        max_retries: int | None = None,
        client: httpx.AsyncClient | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        settings = get_settings()
        self.base_url = (base_url or settings.ollama_base_url).rstrip("/")
        self.model = model or settings.ollama_model
        self.timeout_seconds = (
            timeout_seconds if timeout_seconds is not None else settings.llm_timeout_seconds
        )
        self.max_retries = max_retries if max_retries is not None else settings.llm_max_retries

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
        """Perform targeted review on a single changed file for a specific specialty."""
        messages = build_specialist_messages(category=category, file_diff=file_diff, context=context)

        async def _invoke_and_parse(raw_content: str) -> list[FindingDraft]:
            cleaned = clean_markdown_fences(raw_content)
            try:
                parsed_json = json.loads(cleaned)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Malformed JSON from LLM: {exc}") from exc

            if isinstance(parsed_json, dict) and "findings" in parsed_json:
                container = SpecialistOutputContainer.model_validate(parsed_json)
                return container.findings
            elif isinstance(parsed_json, list):
                return [FindingDraft.model_validate(item) for item in parsed_json]
            elif isinstance(parsed_json, dict):
                # Check if it returned a single finding object by mistake
                try:
                    single = FindingDraft.model_validate(parsed_json)
                    return [single]
                except ValidationError as val_err:
                    raise ValueError(
                        f"Expected dict with 'findings' key, got: {list(parsed_json.keys())}"
                    ) from val_err
            else:
                raise ValueError(f"Unexpected JSON type for findings: {type(parsed_json).__name__}")

        return await self._call_ollama_with_retries(messages=messages, parser_fn=_invoke_and_parse)

    async def synthesize_report(
        self,
        review_context: ReviewContext,
        findings: list[FindingDraft],
    ) -> ReviewSummary:
        """Synthesize overall executive summary, score, and key recommendations."""
        messages = build_synthesis_messages(context=review_context, findings=findings)

        async def _invoke_and_parse(raw_content: str) -> ReviewSummary:
            cleaned = clean_markdown_fences(raw_content)
            try:
                parsed_json = json.loads(cleaned)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Malformed JSON from LLM: {exc}") from exc

            if not isinstance(parsed_json, dict):
                raise ValueError(f"Expected JSON object for ReviewSummary, got {type(parsed_json).__name__}")

            return ReviewSummary.model_validate(parsed_json)

        return await self._call_ollama_with_retries(messages=messages, parser_fn=_invoke_and_parse)

    async def _call_ollama_with_retries(
        self,
        messages: list[dict[str, str]],
        parser_fn: Callable[[str], Awaitable[T]],
    ) -> T:
        """Send chat request to Ollama with retry backoff and timeout handling."""
        endpoint = f"{self.base_url}/api/chat"
        payload = {
            "model": self.model,
            "messages": messages,
            "format": "json",
            "stream": False,
            "options": {
                "temperature": 0.1,
            },
        }

        last_parse_error: Exception | None = None
        total_attempts = self.max_retries + 1

        for attempt in range(1, total_attempts + 1):
            try:
                response = await self._client.post(
                    endpoint,
                    json=payload,
                    timeout=self.timeout_seconds,
                )
            except httpx.TimeoutException as exc:
                raise LLMUnavailableError(
                    f"LLM request timed out after {self.timeout_seconds}s at {endpoint}"
                ) from exc
            except (httpx.ConnectError, httpx.NetworkError) as exc:
                raise LLMUnavailableError(f"Ollama service unavailable at {self.base_url}: {exc}") from exc
            except httpx.HTTPError as exc:
                raise LLMUnavailableError(f"HTTP error communicating with Ollama: {exc}") from exc

            if response.status_code != 200:
                raise LLMUnavailableError(f"Ollama returned HTTP {response.status_code}: {response.text}")

            try:
                body = response.json()
                raw_content = body.get("message", {}).get("content", "")
                if not raw_content:
                    raise ValueError("Ollama response contained empty message content")
            except Exception as exc:
                last_parse_error = exc
                logger.warning(
                    "Ollama response parsing failed on attempt %d/%d: %s",
                    attempt,
                    total_attempts,
                    exc,
                )
                continue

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
        raise LLMOutputError(
            f"Failed to obtain valid LLM output after {total_attempts} attempts: {last_parse_error}"
        )
