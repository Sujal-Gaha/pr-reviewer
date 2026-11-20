"""Privacy-preserving structured metrics instrumentation for PR reviewer operations."""

import json
import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

logger = logging.getLogger("pr_reviewer.metrics")


@dataclass
class ReviewMetrics:
    """In-memory accumulator for review session metrics."""

    review_id: str = ""
    source_type: str = "local_diff"
    operation: str = "review_run"
    files_count: int = 0
    additions: int = 0
    deletions: int = 0
    llm_calls: int = 0
    llm_retries: int = 0
    llm_failures: int = 0
    findings_count: int = 0
    pruned_findings: int = 0
    clamped_findings: int = 0
    raw_findings_count: int = 0
    outcome: str = "ok"
    start_time: float = 0.0

    def to_log_dict(self, duration_ms: float) -> dict[str, Any]:
        """Convert metrics to strictly privacy-preserving JSON line dictionary.

        Zero-Leakage Guarantee: No source code, diff text, prompt contents, or
        credentials are ever included in this record.
        """
        return {
            "timestamp": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            "operation": self.operation,
            "review_id": self.review_id,
            "source_type": self.source_type,
            "files_count": self.files_count,
            "additions": self.additions,
            "deletions": self.deletions,
            "duration_ms": round(duration_ms, 2),
            "llm_calls": self.llm_calls,
            "llm_retries": self.llm_retries,
            "llm_failures": self.llm_failures,
            "findings_count": self.findings_count,
            "pruned_findings": self.pruned_findings,
            "clamped_findings": self.clamped_findings,
            "raw_findings_count": self.raw_findings_count,
            "outcome": self.outcome,
        }


_CURRENT_METRICS: ContextVar[ReviewMetrics | None] = ContextVar("current_review_metrics", default=None)


def get_current_metrics() -> ReviewMetrics | None:
    """Retrieve the current active metrics accumulator for the coroutine context."""
    return _CURRENT_METRICS.get()


def record_llm_call() -> None:
    """Increment the count of LLM API invocations."""
    m = _CURRENT_METRICS.get()
    if m:
        m.llm_calls += 1


def record_llm_retry() -> None:
    """Increment the count of LLM retry attempts."""
    m = _CURRENT_METRICS.get()
    if m:
        m.llm_retries += 1


def record_llm_failure() -> None:
    """Increment the count of LLM fatal errors."""
    m = _CURRENT_METRICS.get()
    if m:
        m.llm_failures += 1


def record_files(files_count: int, additions: int, deletions: int) -> None:
    """Record diff sizing statistics."""
    m = _CURRENT_METRICS.get()
    if m:
        m.files_count = files_count
        m.additions = additions
        m.deletions = deletions


def record_findings_count(count: int) -> None:
    """Record total deduplicated findings discovered."""
    m = _CURRENT_METRICS.get()
    if m:
        m.findings_count = count


def record_location_validation(raw_count: int, pruned_count: int, clamped_count: int) -> None:
    """Record location validation outcome metrics."""
    m = _CURRENT_METRICS.get()
    if m:
        m.raw_findings_count = raw_count
        m.pruned_findings = pruned_count
        m.clamped_findings = clamped_count


def record_outcome(outcome: str) -> None:
    """Record execution outcome ('ok' or 'failed')."""
    m = _CURRENT_METRICS.get()
    if m:
        m.outcome = outcome


@contextmanager
def track_review_metrics(
    review_id: str,
    source_type: str = "local_diff",
    operation: str = "review_run",
) -> Iterator[ReviewMetrics]:
    """Context manager tracking duration and metrics for a review operation.

    Emits a structured JSON line to logger upon exit.
    """
    metrics = ReviewMetrics(
        review_id=review_id,
        source_type=source_type,
        operation=operation,
        start_time=time.perf_counter(),
    )
    token = _CURRENT_METRICS.set(metrics)

    try:
        yield metrics
    except Exception:
        metrics.outcome = "failed"
        raise
    finally:
        duration_ms = (time.perf_counter() - metrics.start_time) * 1000.0
        log_entry = metrics.to_log_dict(duration_ms)
        logger.info(json.dumps(log_entry))
        _CURRENT_METRICS.reset(token)
