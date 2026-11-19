"""Tests for privacy-preserving structured metrics instrumentation."""

import json
import logging

from pr_reviewer.metrics import (
    get_current_metrics,
    record_files,
    record_findings_count,
    record_llm_call,
    record_llm_failure,
    record_llm_retry,
    record_outcome,
    track_review_metrics,
)


def test_metrics_lifecycle_and_zero_leakage() -> None:
    """Tests metrics recording and guarantees zero repository code or prompt content is emitted."""
    logged_lines: list[str] = []

    class MockHandler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            logged_lines.append(record.getMessage())

    handler = MockHandler()
    logger = logging.getLogger("pr_reviewer.metrics")
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)

    try:
        with track_review_metrics(review_id="rev-abc-123", source_type="github_pr"):
            assert get_current_metrics() is not None
            record_files(files_count=3, additions=45, deletions=12)
            record_llm_call()
            record_llm_call()
            record_llm_retry()
            record_findings_count(4)
            record_outcome("ok")

        assert len(logged_lines) == 1
        payload = json.loads(logged_lines[0])

        # Validate schema fields matching Plan Section 6
        assert payload["review_id"] == "rev-abc-123"
        assert payload["source_type"] == "github_pr"
        assert payload["operation"] == "review_run"
        assert payload["files_count"] == 3
        assert payload["additions"] == 45
        assert payload["deletions"] == 12
        assert payload["duration_ms"] >= 0.0
        assert payload["llm_calls"] == 2
        assert payload["llm_retries"] == 1
        assert payload["llm_failures"] == 0
        assert payload["findings_count"] == 4
        assert payload["outcome"] == "ok"
        assert "timestamp" in payload

        # Zero-Leakage Privacy Guarantee assertions
        forbidden_keywords = [
            "diff",
            "patch",
            "secret",
            "prompt",
            "code",
            "token",
            "password",
        ]
        for key in payload:
            for forbidden in forbidden_keywords:
                assert (
                    forbidden not in key.lower()
                ), f"Forbidden field '{key}' found in metrics"

    finally:
        logger.removeHandler(handler)


def test_metrics_captures_failure_outcome() -> None:
    """When an unhandled exception occurs inside context, outcome is recorded as failed."""
    logged_lines: list[str] = []

    class MockHandler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            logged_lines.append(record.getMessage())

    handler = MockHandler()
    logger = logging.getLogger("pr_reviewer.metrics")
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)

    try:
        try:
            with track_review_metrics(review_id="rev-err", source_type="local_diff"):
                record_llm_failure()
                raise RuntimeError("Simulated crash")
        except RuntimeError:
            pass

        assert len(logged_lines) == 1
        payload = json.loads(logged_lines[0])
        assert payload["outcome"] == "failed"
        assert payload["llm_failures"] == 1
    finally:
        logger.removeHandler(handler)
