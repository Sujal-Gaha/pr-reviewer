"""Reproducible evaluation harness for AI Pull Request Reviewer against ground-truth labels.

Executes N=3 trials per labeled diff in isolated temporary storage directories,
matching discovered findings against ground-truth labels and computing:
  - Latency (median & max ms)
  - LLM calls, retries, and failure rates
  - Precision, Recall, and False Positive counts
  - Line hallucination rate (pruned/clamped / raw specialist findings)
  - Structured output validity rate

Generates docs/eval-results.json (aggregates and identifiers only, zero diff text).
"""

from __future__ import annotations

import asyncio
import json
import logging
import statistics
import sys
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from rich import box
from rich.console import Console
from rich.table import Table

from pr_reviewer.config import Settings
from pr_reviewer.diff.redactor import redact_secrets
from pr_reviewer.engine.graph import compile_reviewer_graph
from pr_reviewer.engine.state import ReviewerState
from pr_reviewer.engine.validator import _normalize_path
from pr_reviewer.llm.fake import FakeReviewerModel
from pr_reviewer.llm.ollama import OllamaReviewerModel
from pr_reviewer.llm.protocol import ReviewerModel
from pr_reviewer.metrics import track_review_metrics
from pr_reviewer.schemas.findings import Severity

console = Console()

# Severity hierarchy for min_severity comparison
SEVERITY_ORDER: dict[str, int] = {
    Severity.INFO.value: 1,
    Severity.LOW.value: 2,
    Severity.MEDIUM.value: 3,
    Severity.HIGH.value: 4,
    Severity.CRITICAL.value: 5,
}

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent
API_DIR = ROOT_DIR / "apps" / "api"
LABELS_PATH = API_DIR / "eval" / "labels.yaml"
SAMPLE_DATA_DIR = API_DIR / "sample_data"
EVAL_RESULTS_PATH = ROOT_DIR / "docs" / "eval-results.json"


@dataclass
class TrialResult:
    trial_index: int
    duration_ms: float
    llm_calls: int
    llm_retries: int
    llm_failures: int
    raw_findings_count: int
    pruned_findings: int
    clamped_findings: int
    findings_count: int
    structured_valid: bool
    true_positives: int
    false_positives: int
    false_negatives: int
    precision: float
    recall: float


@dataclass
class DiffEvalSummary:
    diff_name: str
    trials_count: int
    expected_findings_count: int
    median_duration_ms: float
    max_duration_ms: float
    avg_llm_calls: float
    total_retries: int
    total_failures: int
    avg_precision: float
    avg_recall: float
    total_false_positives: int
    line_hallucination_rate: float
    structured_validity_rate: float
    trials: list[TrialResult] = field(default_factory=list)


def _check_ollama_ready(settings: Settings) -> tuple[bool, str]:
    """Test if live Ollama server is reachable and contains the configured model."""
    try:
        import httpx

        resp = httpx.get(f"{settings.ollama_base_url}/api/tags", timeout=3.0)
        if resp.status_code == 200:
            data = resp.json()
            models = [m.get("name", "") for m in data.get("models", [])]
            target = settings.ollama_model
            found = any(
                m == target or m.startswith(f"{target}:") or target.startswith(f"{m}:") for m in models
            )
            if found:
                return True, settings.ollama_model
            return False, f"Model '{target}' not found (available: {models})"
        return False, f"Ollama HTTP {resp.status_code}"
    except Exception as exc:
        return False, f"Ollama unreachable: {exc}"


def _match_finding_to_labels(
    finding: dict[str, Any],
    labels: list[dict[str, Any]],
    matched_indices: set[int],
) -> int | None:
    """Find matching label index for finding based on file, category, proximity, and min_severity."""
    f_file = _normalize_path(finding.get("file_path", ""))
    f_cat = str(finding.get("category", "")).lower()
    f_sev = str(finding.get("severity", "")).lower()
    f_start = int(finding.get("line_start", 0))
    f_end = int(finding.get("line_end", 0))
    f_sev_rank = SEVERITY_ORDER.get(f_sev, 0)

    for idx, label in enumerate(labels):
        if idx in matched_indices:
            continue

        l_file = _normalize_path(label.get("file", ""))
        l_cat = str(label.get("category", "")).lower()
        l_min_sev = str(label.get("min_severity", "info")).lower()
        l_min_sev_rank = SEVERITY_ORDER.get(l_min_sev, 0)
        l_start = int(label.get("line_start", 0))
        l_end = int(label.get("line_end", 0))

        # 1. Path check
        if f_file != l_file and not f_file.endswith(l_file) and not l_file.endswith(f_file):
            continue

        # 2. Category check
        if f_cat != l_cat:
            continue

        # 3. Severity check
        if f_sev_rank < l_min_sev_rank:
            continue

        # 4. Proximity / interval match (+/- 2 lines or range overlap)
        overlap = f_start <= l_end and f_end >= l_start
        proximity = abs(f_start - l_start) <= 2 or abs(f_end - l_end) <= 2
        if overlap or proximity:
            return idx

    return None


async def _run_single_trial(
    diff_name: str,
    diff_text: str,
    labels: list[dict[str, Any]],
    trial_idx: int,
    model: ReviewerModel,
    temp_dir: Path,
) -> TrialResult:
    """Run one evaluation trial in a temporary SQLite database directory."""
    checkpoint_db = temp_dir / f"checkpoint_trial_{trial_idx}.db"
    thread_id = f"eval-{diff_name}-{trial_idx}"
    redacted_diff, _ = redact_secrets(diff_text)

    captured_metrics: dict[str, Any] = {}

    class MetricsCaptureHandler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            try:
                data = json.loads(record.getMessage())
                if data.get("operation") == "review_run":
                    captured_metrics.update(data)
            except Exception:
                pass

    m_handler = MetricsCaptureHandler()
    m_logger = logging.getLogger("pr_reviewer.metrics")
    m_logger.addHandler(m_handler)
    m_logger.setLevel(logging.INFO)

    structured_valid = False
    findings: list[dict[str, Any]] = []

    try:
        with track_review_metrics(review_id=thread_id, source_type="local_diff", operation="review_run"):
            async with AsyncSqliteSaver.from_conn_string(str(checkpoint_db)) as checkpointer:
                await checkpointer.setup()
                graph = compile_reviewer_graph(checkpointer=checkpointer, model=model)
                config: RunnableConfig = {"configurable": {"thread_id": thread_id}}

                initial_state: ReviewerState = {
                    "raw_diff": redacted_diff,
                    "review_id": thread_id,
                    "source_type": "local_diff",
                }

                res = await graph.ainvoke(initial_state, config=config)
                state = dict(res) if isinstance(res, dict) else {}

                findings = state.get("deduplicated_findings", [])
                summary = state.get("review_summary", {})
                if summary and ("score" in summary or "overall_risk" in summary):
                    structured_valid = True
    finally:
        m_logger.removeHandler(m_handler)

    # Calculate classification metrics
    matched_label_indices: set[int] = set()
    true_positives = 0
    false_positives = 0

    if not labels:
        # Negative control
        if not findings:
            precision = 1.0
            recall = 1.0
            false_positives = 0
            false_negatives = 0
        else:
            false_positives = len(findings)
            precision = 0.0
            recall = 1.0
            false_negatives = 0
    else:
        for finding in findings:
            m_idx = _match_finding_to_labels(finding, labels, matched_label_indices)
            if m_idx is not None:
                true_positives += 1
                matched_label_indices.add(m_idx)
            else:
                false_positives += 1

        false_negatives = len(labels) - len(matched_label_indices)
        precision = (
            true_positives / (true_positives + false_positives)
            if (true_positives + false_positives) > 0
            else 0.0
        )
        recall = true_positives / len(labels) if labels else 1.0

    return TrialResult(
        trial_index=trial_idx,
        duration_ms=float(captured_metrics.get("duration_ms", 0.0)),
        llm_calls=int(captured_metrics.get("llm_calls", 0)),
        llm_retries=int(captured_metrics.get("llm_retries", 0)),
        llm_failures=int(captured_metrics.get("llm_failures", 0)),
        raw_findings_count=int(captured_metrics.get("raw_findings_count", len(findings))),
        pruned_findings=int(captured_metrics.get("pruned_findings", 0)),
        clamped_findings=int(captured_metrics.get("clamped_findings", 0)),
        findings_count=len(findings),
        structured_valid=structured_valid,
        true_positives=true_positives,
        false_positives=false_positives,
        false_negatives=false_negatives,
        precision=round(precision, 4),
        recall=round(recall, 4),
    )


async def evaluate_suite(num_trials: int = 3) -> dict[str, Any]:
    """Execute evaluation for all labeled diffs across num_trials."""
    if not LABELS_PATH.exists():
        console.print(f"[bold red]Error: Labels file not found at {LABELS_PATH}[/bold red]")
        sys.exit(1)

    labels_content = LABELS_PATH.read_text(encoding="utf-8")
    labels_dataset: dict[str, list[dict[str, Any]]] = yaml.safe_load(labels_content) or {}

    settings = Settings()
    ollama_ready, reason = _check_ollama_ready(settings)

    if ollama_ready:
        model: ReviewerModel = OllamaReviewerModel()
        model_name = settings.ollama_model
        model_desc = f"Ollama {model_name}"
        console.print(f"[bold green]Running evaluation against live model: {model_name}[/bold green]")
    else:
        model = FakeReviewerModel()
        model_name = "FakeReviewerModel"
        model_desc = f"FakeReviewerModel (Offline Fallback — {reason})"
        console.print(
            f"[bold yellow]Notice: Live Ollama not available ({reason}).[/bold yellow]\n"
            f"[dim]Running reproducible evaluation against deterministic FakeReviewerModel.[/dim]\n"
        )

    summaries: list[DiffEvalSummary] = []

    for diff_filename, labels in labels_dataset.items():
        diff_file = SAMPLE_DATA_DIR / diff_filename
        if not diff_file.exists():
            console.print(
                f"[yellow]Warning: Sample diff '{diff_filename}' not found on disk; skipping.[/yellow]"
            )
            continue

        diff_text = diff_file.read_text(encoding="utf-8")
        trials: list[TrialResult] = []

        console.print(
            f"[cyan]Evaluating {diff_filename} ({len(labels)} expected findings, {num_trials} trials)...[/cyan]"
        )

        with tempfile.TemporaryDirectory() as tmp_str:
            tmp_path = Path(tmp_str)
            for trial_i in range(1, num_trials + 1):
                trial_res = await _run_single_trial(
                    diff_name=diff_filename,
                    diff_text=diff_text,
                    labels=labels,
                    trial_idx=trial_i,
                    model=model,
                    temp_dir=tmp_path,
                )
                trials.append(trial_res)

        # Aggregate statistics for diff
        durations = [t.duration_ms for t in trials]
        precisions = [t.precision for t in trials]
        recalls = [t.recall for t in trials]
        total_raw = sum(t.raw_findings_count for t in trials)
        total_pruned_clamped = sum(t.pruned_findings + t.clamped_findings for t in trials)
        line_hallucination_rate = total_pruned_clamped / total_raw if total_raw > 0 else 0.0

        summary = DiffEvalSummary(
            diff_name=diff_filename,
            trials_count=len(trials),
            expected_findings_count=len(labels),
            median_duration_ms=round(statistics.median(durations), 2),
            max_duration_ms=round(max(durations), 2),
            avg_llm_calls=round(statistics.mean([t.llm_calls for t in trials]), 1),
            total_retries=sum(t.llm_retries for t in trials),
            total_failures=sum(t.llm_failures for t in trials),
            avg_precision=round(statistics.mean(precisions), 4),
            avg_recall=round(statistics.mean(recalls), 4),
            total_false_positives=sum(t.false_positives for t in trials),
            line_hallucination_rate=round(line_hallucination_rate, 4),
            structured_validity_rate=round(sum(1 for t in trials if t.structured_valid) / len(trials), 4),
            trials=trials,
        )
        summaries.append(summary)

    # Global aggregate metrics
    all_trials = [t for s in summaries for t in s.trials]
    all_durations = [t.duration_ms for t in all_trials]
    global_total_raw = sum(t.raw_findings_count for t in all_trials)
    global_total_pruned_clamped = sum(t.pruned_findings + t.clamped_findings for t in all_trials)

    overall_metrics = {
        "timestamp": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "model_backend": model_desc,
        "is_live_ollama": ollama_ready,
        "trials_per_diff": num_trials,
        "total_diffs_evaluated": len(summaries),
        "overall_median_duration_ms": round(statistics.median(all_durations), 2) if all_durations else 0.0,
        "overall_max_duration_ms": round(max(all_durations), 2) if all_durations else 0.0,
        "overall_avg_precision": round(statistics.mean([s.avg_precision for s in summaries]), 4)
        if summaries
        else 0.0,
        "overall_avg_recall": round(statistics.mean([s.avg_recall for s in summaries]), 4)
        if summaries
        else 0.0,
        "overall_total_false_positives": sum(s.total_false_positives for s in summaries),
        "overall_line_hallucination_rate": round(global_total_pruned_clamped / global_total_raw, 4)
        if global_total_raw > 0
        else 0.0,
        "overall_structured_validity_rate": round(
            sum(1 for t in all_trials if t.structured_valid) / len(all_trials), 4
        )
        if all_trials
        else 0.0,
        "overall_llm_calls": sum(t.llm_calls for t in all_trials),
        "overall_llm_retries": sum(t.llm_retries for t in all_trials),
        "overall_llm_failures": sum(t.llm_failures for t in all_trials),
        "diff_summaries": [asdict(s) for s in summaries],
    }

    # Render results table in terminal
    _render_results_table(summaries, overall_metrics)

    # Write docs/eval-results.json (identifiers and metrics only, zero diff text)
    EVAL_RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    EVAL_RESULTS_PATH.write_text(json.dumps(overall_metrics, indent=2), encoding="utf-8")

    console.print(
        f"\n[bold green]Evaluation results successfully written to: {EVAL_RESULTS_PATH}[/bold green]"
    )
    return overall_metrics


def _render_results_table(summaries: list[DiffEvalSummary], overall: dict[str, Any]) -> None:
    """Render Rich results table."""
    table = Table(
        title=f"AI PR Reviewer Evaluation Results ({overall['model_backend']})",
        box=box.ROUNDED,
        header_style="bold magenta",
        show_lines=True,
    )
    table.add_column("Sample Diff", style="cyan", width=26)
    table.add_column("Expected", justify="center", width=10)
    table.add_column("Precision", justify="center", width=12)
    table.add_column("Recall", justify="center", width=12)
    table.add_column("FP Count", justify="center", width=10)
    table.add_column("Med Latency", justify="right", width=13)
    table.add_column("Halluc. Rate", justify="center", width=13)
    table.add_column("Valid Schema", justify="center", width=13)

    for s in summaries:
        prec_style = "green" if s.avg_precision >= 0.8 else "yellow" if s.avg_precision >= 0.5 else "red"
        rec_style = "green" if s.avg_recall >= 0.8 else "yellow" if s.avg_recall >= 0.5 else "red"
        table.add_row(
            s.diff_name,
            str(s.expected_findings_count),
            f"[{prec_style}]{s.avg_precision * 100:.1f}%[/{prec_style}]",
            f"[{rec_style}]{s.avg_recall * 100:.1f}%[/{rec_style}]",
            str(s.total_false_positives),
            f"{s.median_duration_ms:.1f} ms",
            f"{s.line_hallucination_rate * 100:.1f}%",
            f"{s.structured_validity_rate * 100:.0f}%",
        )

    console.print(table)


def main() -> None:
    num_trials = 3
    if len(sys.argv) > 1 and sys.argv[1].isdigit():
        num_trials = int(sys.argv[1])
    asyncio.run(evaluate_suite(num_trials=num_trials))


if __name__ == "__main__":
    main()
