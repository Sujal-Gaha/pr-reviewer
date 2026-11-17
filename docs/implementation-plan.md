# AI Pull Request Reviewer — Phased Implementation Plan (v1.1)

- **Project:** AI Pull Request Reviewer (Project 07)
- **Source Specification:** `/home/sujal/Downloads/LangChain_LangGraph_10_Projects_FINAL/07_pr_reviewer.pdf`
- **Architectural Benchmark & Precedent:** `/home/sujal/programming/personal/study-tutor`
- **Date:** 2026-11-16
- **Status:** v1.1 Hardened (Post-Architectural Review Remediation)

---

## 1. System Overview & Project Goals

The **AI Pull Request Reviewer** is an automated, high-precision code review system designed to analyze local Git diffs, commit ranges, or GitHub pull requests. It extracts changed hunks, strips secrets, runs parallel specialist analysis agents across **Correctness**, **Security**, and **Maintainability**, validates finding line locations against actual diff intervals, deduplicates findings, corroborates them against static analysis tools (Ruff, Bandit), and generates actionable, structured review reports.

Any external posting (e.g. submitting review comments to GitHub) is strictly read-only by default and requires human-in-the-loop approval via an interrupt-driven workflow.

### Core Concepts

1. **Git Tools & Unified Diff Parsing:** Robust parsing of unified diffs with exact file, hunk, and line number resolution for added/modified lines, including extraction of enclosing scope headers (`@@ ... @@ symbol`).
2. **Parallel Specialist Analysis:** Concurrent LLM analysis nodes evaluating distinct quality dimensions (`Correctness`, `Security`, `Maintainability`) without cross-contamination.
3. **Programmatic Location Validation:** Algorithmic verification (`LocationValidator`) ensuring every finding references an actual changed line, eliminating hallucinated line citations before storage or comment publishing.
4. **Structured Findings & Deduplication:** Standardized schema (`file`, `line_start`, `line_end`, `category`, `severity`, `title`, `description`, `suggestion`) with intelligent fingerprint-based deduplication and severity ranking.
5. **Corroboration via Static Analysis:** Dynamic execution of local linters and security scanners (Ruff, Bandit) with fallback staging for standalone diffs and capability discovery.
6. **Human-in-the-Loop Gating:** Compiled LangGraph engine using persistent SQLite checkpoints (`AsyncSqliteSaver`) and `interrupt()` to hold external actions until explicitly approved.
7. **Zero-Leakage Privacy & Security:** Pre-LLM secret redaction (`[REDACTED_SECRET]`), calibration of the security specialist to treat masked tokens as confirmed vulnerabilities, filtering of binaries/lockfiles, and zero logging of private repository code, diff contents, or tokens.

---

## 2. Architecture & Tech Stack (Directly Derived from `study-tutor`)

```mermaid
flowchart TD
  subgraph Client Layer
    Browser["React 19 SPA<br/>(Vite, Tailwind v4, TanStack Query)"]
    CLI["CLI Runner<br/>(pr-reviewer)"]
  end

  subgraph API & Engine ["FastAPI App (uv · Python 3.13)"]
    Router["FastAPI Routers<br/>(health, reviews, github, guidelines)"]
    Service["ReviewerService<br/>(per-review asyncio.Lock & graph execution)"]
    Graph["LangGraph Parallel Engine<br/>(AsyncSqliteSaver)"]
  end

  subgraph Storage & External Layer
    Model["ReviewerModel Protocol<br/>(Ollama qwen2.5-coder:7b / FakeReviewerModel)"]
    SQLite[("reviewer.db<br/>aiosqlite tables: repos, reviews, findings")]
    Checkpoints[("checkpoints.db<br/>LangGraph state snapshots")]
    Chroma[("ChromaDB<br/>Coding guidelines & style rules")]
    StaticTools["Static Analyzers<br/>(Ruff, Bandit with capability detection)"]
    GitHubAPI["GitHub REST API<br/>(Read-only diffs / Approved comments)"]
  end

  Browser -- "/api/* JSON + SSE" --> Router
  CLI -- "in-process or HTTP" --> Service
  Router --> Service
  Service --> Graph
  Graph --> Model
  Graph --> Checkpoints
  Graph --> SQLite
  Graph --> Chroma
  Graph --> StaticTools
  Graph --> GitHubAPI
```

### Stack Alignment Specification

| Component                   | Standard from `study-tutor`                                         | Implementation in `pr-reviewer`                                              |
| --------------------------- | ------------------------------------------------------------------- | ---------------------------------------------------------------------------- |
| **Repository Layout**       | pnpm workspace (`apps/web`, `packages/*`) + uv project (`apps/api`) | pnpm workspace (`apps/web`, `packages/*`) + uv project (`apps/api`)          |
| **Backend Runtime**         | Python 3.13 via `uv`                                                | Python 3.13 via `uv`                                                         |
| **Backend Framework**       | FastAPI, Pydantic v2, `pydantic-settings`                           | FastAPI, Pydantic v2, `pydantic-settings`                                    |
| **Graph / Workflow Engine** | LangGraph 1.2+ (`StateGraph`, `interrupt()`, `AsyncSqliteSaver`)    | LangGraph 1.2+ with parallel fan-out branches and human-in-the-loop gate     |
| **Primary LLM**             | Ollama `qwen3:4b`                                                   | Ollama `qwen2.5-coder:7b` (code-optimized)                                   |
| **LLM Abstraction**         | Protocol + `OllamaModel` + `FakeModel`                              | `ReviewerModel` protocol + `OllamaReviewerModel` + `FakeReviewerModel`       |
| **Test Strategy**           | 100% deterministic tests using Fake Model (no GPU/Ollama required)  | 100% deterministic tests using `FakeReviewerModel` and git fixtures          |
| **Relational Database**     | SQLite via `aiosqlite` with foreign keys enabled and repositories   | SQLite via `aiosqlite` (`data/reviewer.db`) with `PRAGMA foreign_keys = ON;` |
| **Vector Database**         | ChromaDB (`nomic-embed-text`) for document grounding                | ChromaDB (`nomic-embed-text`) for coding guidelines & style standards        |
| **Frontend Framework**      | React 19, TypeScript, Vite, Tailwind CSS v4                         | React 19, TypeScript, Vite, Tailwind CSS v4                                  |
| **State & Data Fetching**   | TanStack Query v5, SSE streaming consumer                           | TanStack Query v5, SSE streaming consumer (`fetch` + reader)                 |
| **Type Synchronization**    | `openapi-typescript` (`packages/api-types`)                         | `openapi-typescript` (`packages/api-types`)                                  |
| **Metrics & Observability** | `study_tutor.metrics` JSON lines (`ContextVar`), zero code logged   | `pr_reviewer.metrics` JSON lines (latency, tool calls, retries, diff stats)  |
| **Error Handling**          | `AppError` hierarchy returning `{detail: str, code: str}`           | `AppError` hierarchy returning `{detail: str, code: str}`                    |
| **Contract Verification**   | `test_docs.py` ensures README and `architecture.md` stay in sync    | `test_docs.py` asserts all graph nodes, settings, and routes match docs      |

### `ReviewerModel` Protocol Definition

```python
from typing import Protocol
from pr_reviewer.schemas.findings import FindingCategory, FindingDraft, ReviewSummary
from pr_reviewer.diff.schemas import FileDiff, ReviewContext

class ReviewerModel(Protocol):
    """Protocol defining all LLM capabilities. Implemented by OllamaReviewerModel and FakeReviewerModel."""

    async def review_specialist(
        self, category: FindingCategory, file_diff: FileDiff, context: ReviewContext
    ) -> list[FindingDraft]:
        """Perform targeted review on a single changed file for a specific specialty."""
        ...

    async def synthesize_report(
        self, review_context: ReviewContext, findings: list[FindingDraft]
    ) -> ReviewSummary:
        """Synthesize overall executive summary, score, and key recommendations."""
        ...
```

---

## 3. Monorepo Project Layout

```
.
├── apps/
│   ├── api/
│   │   ├── package.json
│   │   ├── pyproject.toml
│   │   ├── sample_data/               # Sample diffs and PR fixtures
│   │   ├── scripts/
│   │   │   ├── setup.py               # Automated environment & DB setup
│   │   │   └── reset_db.py            # Reset database & vector storage
│   │   ├── src/
│   │   │   └── pr_reviewer/
│   │   │       ├── __init__.py
│   │   │       ├── config.py          # Settings(BaseSettings) with REVIEWER_ prefix
│   │   │       ├── errors.py          # Domain exception hierarchy (AppError, InvalidDiffError, etc.)
│   │   │       ├── metrics.py         # Latency, tool calls, retry instrumentation
│   │   │       ├── logging_setup.py   # Redacted logging configuration
│   │   │       ├── clock.py           # Injectable UTC Clock
│   │   │       ├── diff/              # Git diff parser, secret redactor, filters
│   │   │       │   ├── parser.py      # Unified diff parser & line interval tracker
│   │   │       │   ├── redactor.py    # High-entropy secret scrubbing engine
│   │   │       │   ├── filters.py     # Binary, lockfile, and size filter
│   │   │       │   └── schemas.py     # FileDiff, Hunk, DiffSummary models
│   │   │       ├── schemas/           # Domain Pydantic schemas (findings, reports)
│   │   │       │   ├── findings.py    # FindingDraft, Finding, Severity, Category
│   │   │       │   ├── review.py      # ReviewCreate, ReviewView, ReviewAdvanceCommand
│   │   │       │   └── events.py      # SSE event models
│   │   │       ├── llm/               # Protocol, prompts, Ollama & Fake models
│   │   │       │   ├── protocol.py    # ReviewerModel Protocol
│   │   │       │   ├── prompts.py     # Fenced specialist prompts
│   │   │       │   ├── ollama.py      # OllamaReviewerModel with retries & timeouts
│   │   │       │   └── fake.py        # FakeReviewerModel for deterministic testing
│   │   │       ├── db/                # aiosqlite schema, connection & repositories
│   │   │       │   ├── schema.sql     # DDL with strict foreign keys & indices
│   │   │       │   ├── database.py    # Database connection manager with PRAGMA foreign_keys
│   │   │       │   └── repositories.py# Repository classes for reviews and findings
│   │   │       ├── engine/            # LangGraph graph, state, nodes, routing
│   │   │       │   ├── state.py       # ReviewerState TypedDict
│   │   │       │   ├── nodes.py       # Review nodes, synthesis, and human gate
│   │   │       │   ├── validator.py   # LocationValidator ensuring findings match modified lines
│   │   │       │   ├── dedup.py       # Fingerprint deduplicator & severity ranker
│   │   │       │   └── graph.py       # StateGraph builder and compiler
│   │   │       ├── static_analysis/   # Ruff & Bandit runners and correlator
│   │   │       │   ├── runner.py      # Execution with capability checks & temp staging
│   │   │       │   └── correlator.py  # Merges linter alerts with LLM findings
│   │   │       ├── guidelines/        # ChromaDB guideline store & embedding
│   │   │       │   ├── store.py       # Vector storage using nomic-embed-text
│   │   │       │   └── parser.py      # Ingests team style guides and conventions
│   │   │       ├── github/            # Read-only fetcher and approved poster
│   │   │       │   ├── client.py      # Async GitHub REST client with rate-limit handling
│   │   │       │   └── poster.py      # Approved comment publisher
│   │   │       ├── service.py         # ReviewerService with per-review asyncio.Lock
│   │   │       ├── cli/               # CLI entry points and rich formatters
│   │   │       │   ├── main.py        # pr-reviewer CLI commands
│   │   │       │   └── formatter.py   # Rich console output formatter
│   │   │       ├── api/               # FastAPI application, routers & SSE
│   │   │       │   ├── app.py         # Factory with lifespan, CORS, and error envelopes
│   │   │       │   ├── deps.py        # FastAPI dependencies (service, repositories, settings)
│   │   │       │   ├── routes/
│   │   │       │   │   ├── health.py
│   │   │       │   │   ├── reviews.py # POST review, GET review, POST advance
│   │   │       │   │   ├── stream.py  # SSE event streaming
│   │   │       │   │   ├── github.py
│   │   │       │   │   └── guidelines.py
│   │   │       │   └── openapi.py     # Schema generator for packages/api-types
│   │   │       └── demo.py            # Scripted restart-resilient demo
│   │   └── tests/
│   │       ├── conftest.py            # Shared fixtures, temp databases, fake models
│   │       ├── fixtures/              # Clean, leak, binary, empty, malformed diffs
│   │       ├── test_diff_parser.py
│   │       ├── test_redactor.py
│   │       ├── test_validator.py      # Tests location validation & hallucination pruning
│   │       ├── test_llm_model.py
│   │       ├── test_graph.py          # Parallel execution & acyclic termination tests
│   │       ├── test_failures.py       # Explicit tests for the 4 PDF failure paths
│   │       ├── test_dedup.py
│   │       ├── test_api_reviews.py
│   │       ├── test_github_integration.py
│   │       ├── test_static_analysis.py
│   │       ├── test_guidelines.py
│   │       ├── test_restart.py        # Recovery after simulated process crash
│   │       └── test_docs.py           # Asserts architecture.md & README coverage
│   └── web/
│       ├── package.json
│       ├── vite.config.ts
│       ├── tsconfig.json
│       └── src/
│           ├── api/                   # Typed client & SSE consumer
│           │   ├── client.ts
│           │   └── sse.ts
│           ├── components/ui/         # Accessible UI Kit (WCAG contrast compliant)
│           │   ├── Badge.tsx
│           │   ├── Button.tsx
│           │   ├── Card.tsx
│           │   ├── Modal.tsx
│           │   └── Alert.tsx
│           ├── features/
│           │   ├── dashboard/         # Reviews history and quick trigger
│           │   ├── review/            # Detailed report, diff viewer, findings
│           │   │   ├── ReviewView.tsx
│           │   │   ├── DiffViewer.tsx
│           │   │   ├── FindingCard.tsx
│           │   │   └── ApprovalModal.tsx
│           │   └── guidelines/        # Guideline upload and management
│           └── test/                  # MSW mocks and Vitest component tests
├── packages/
│   └── api-types/                     # TypeScript definitions from openapi.json
│       ├── package.json
│       ├── openapi.json
│       └── src/schema.d.ts
├── docs/
│   ├── architecture.md               # Mermaid diagrams, node tables, privacy model
│   ├── evaluation.md                 # Real-model latency, accuracy, and retry logs
│   ├── review-report.md              # Architectural audit report
│   └── implementation-plan.md        # This document
├── package.json                       # pnpm root scripts
└── pnpm-workspace.yaml
```

---

## 4. LangGraph Workflow & State Specification

### Graph State (`ReviewerState`)

State is strictly JSON-serializable to support flawless `AsyncSqliteSaver` checkpointing:

```python
class ReviewerState(TypedDict, total=False):
    review_id: str
    repo_path_or_url: str
    source_type: Literal["local_diff", "git_range", "github_pr"]
    raw_diff: str
    parsed_files: list[dict[str, Any]]           # Serialized list of FileDiff
    guidelines: list[dict[str, Any]]             # Relevant guideline passages from ChromaDB
    static_analysis_alerts: list[dict[str, Any]]    # Alerts from Ruff/Bandit

    # Specialist outputs (accumulated in isolated state keys to prevent race conditions)
    correctness_findings: list[dict[str, Any]]
    security_findings: list[dict[str, Any]]
    maintainability_findings: list[dict[str, Any]]

    # Post-processed outputs
    validated_findings: list[dict[str, Any]]     # After location validation
    deduplicated_findings: list[dict[str, Any]]    # After deduplication & ranking
    review_summary: dict[str, Any]               # Overview, stats, risk score

    # Human approval gate
    approval_status: Literal["pending", "approved", "rejected", "modified"]
    approved_actions: list[str]                  # e.g., ["export_markdown", "post_github"]
    external_action_results: list[dict[str, Any]]

    error: dict[str, str] | None
```

### Graph Execution Nodes

```mermaid
flowchart TD
  START((start)) --> ingest_diff
  ingest_diff --> parse_and_redact
  parse_and_redact -- "empty/binary" --> empty_diff_report
  parse_and_redact -- "has code" --> retrieve_guidelines

  retrieve_guidelines --> fan_out{"parallel fan-out"}
  fan_out --> review_correctness
  fan_out --> review_security
  fan_out --> review_maintainability

  review_correctness --> fan_in{"fan-in"}
  review_security --> fan_in
  review_maintainability --> fan_in

  fan_in --> validate_locations["validate_locations<br/>(prune line hallucinations)"]
  validate_locations --> deduplicate_and_rank
  deduplicate_and_rank --> static_analysis_compare
  static_analysis_compare --> synthesize_report
  synthesize_report --> human_approval_gate

  human_approval_gate -- "interrupt(wait for approval)" --> post_or_export
  post_or_export --> finish
  empty_diff_report --> finish
  finish --> END((end))
```

1. **`ingest_diff`**: Reads diff from file, git CLI, or GitHub API.
2. **`parse_and_redact`**: Parses unified diff hunks, computes old/new line numbers and changed line intervals (`set[tuple[int, int]]`), extracts enclosing scope headers (`@@ ... @@ symbol`), filters out lockfiles/binaries, and redacts secrets into `[REDACTED_SECRET]`.
3. **`retrieve_guidelines`**: Queries ChromaDB with changed file paths and summary context to retrieve applicable repository standards.
4. **`review_correctness`** _(Parallel)_: Specialist analysis on edge cases, off-by-one errors, null handling, logic bugs.
5. **`review_security`** _(Parallel)_: Specialist analysis on OWASP vulnerabilities, command injection, path traversal, tainted input, insecure dependencies, and hardcoded `[REDACTED_SECRET]` tokens.
6. **`review_maintainability`** _(Parallel)_: Specialist analysis on naming, complexity, docstrings, type annotations, dead code.
7. **`validate_locations`**: Runs `LocationValidator` verifying that every finding's line coordinates fall inside a changed hunk. Findings referencing unchanged context are clamped or reclassified to file-level notes.
8. **`deduplicate_and_rank`**: Merges overlapping findings using a fuzzy location and rule fingerprint; orders findings by severity (`critical` > `high` > `medium` > `low` > `info`).
9. **`static_analysis_compare`**: Matches Ruff/Bandit outputs against LLM findings; boosts confidence score for findings verified by static analysis.
10. **`synthesize_report`**: Compiles the executive review Markdown report with risk assessment, key highlights, and inline suggestions.
11. **`human_approval_gate`**: Calls `interrupt()` presenting the report and proposed actions. Graph state is safely committed to SQLite checkpoints. Resumes only when approved via `ReviewAdvanceCommand`.
12. **`post_or_export`**: Executes approved side effects (e.g., outputs formatted markdown to disk or calls GitHub API to create review comments).
13. **`finish`**: Finalizes status and records durable records in `reviewer.db`.

### Graph Termination & Loop Bound Guarantee

The review graph is designed as a Directed Acyclic Graph (DAG) with a single checkpointed interrupt barrier.

- **Termination Proof:** The graph has no cycle or loop edge. Starting at `START`, the sequence of nodes executes monotonically to `finish` in at most 12 steps.
- **Safety Backstop:** Compiled with `recursion_limit=50`. Verified by automated test `test_graph_termination_bounded_steps`.

---

## 5. Domain Models & Relational SQLite Schema (`data/reviewer.db`)

Following `study-tutor`'s strict separation between checkpoint snapshots (`data/checkpoints.db`) and relational domain queries (`data/reviewer.db`), with foreign key integrity enforced:

```sql
-- Enforce referential integrity on every connection: PRAGMA foreign_keys = ON;

-- Repositories tracked
CREATE TABLE IF NOT EXISTS repositories (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    vcs_type TEXT NOT NULL DEFAULT 'git',
    path_or_url TEXT NOT NULL,
    created_at TEXT NOT NULL
);

-- Review Sessions
CREATE TABLE IF NOT EXISTS reviews (
    id TEXT PRIMARY KEY,
    repository_id TEXT REFERENCES repositories(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    source_type TEXT NOT NULL CHECK(source_type IN ('local_diff', 'git_range', 'github_pr')),
    status TEXT NOT NULL CHECK(status IN ('pending', 'analyzing', 'awaiting_approval', 'completed', 'failed')),
    raw_diff_hash TEXT NOT NULL,
    summary_markdown TEXT,
    risk_score TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Changed Files per Review
CREATE TABLE IF NOT EXISTS review_files (
    id TEXT PRIMARY KEY,
    review_id TEXT NOT NULL REFERENCES reviews(id) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('added', 'modified', 'deleted')),
    additions INTEGER NOT NULL DEFAULT 0,
    deletions INTEGER NOT NULL DEFAULT 0,
    patch_summary TEXT
);

-- Structured Review Findings
CREATE TABLE IF NOT EXISTS findings (
    id TEXT PRIMARY KEY,
    review_id TEXT NOT NULL REFERENCES reviews(id) ON DELETE CASCADE,
    file_id TEXT REFERENCES review_files(id) ON DELETE CASCADE,
    category TEXT NOT NULL CHECK(category IN ('correctness', 'security', 'maintainability')),
    severity TEXT NOT NULL CHECK(severity IN ('critical', 'high', 'medium', 'low', 'info')),
    file_path TEXT NOT NULL,
    line_start INTEGER NOT NULL,
    line_end INTEGER NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    suggestion TEXT,
    code_snippet TEXT,
    corroborated_by_tool TEXT,
    status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open', 'accepted', 'dismissed')),
    dedupe_fingerprint TEXT NOT NULL,
    created_at TEXT NOT NULL
);

-- Coding Guidelines (Metadata; Vectors in ChromaDB)
CREATE TABLE IF NOT EXISTS guidelines (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    category TEXT NOT NULL,
    content TEXT NOT NULL,
    chunk_count INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

-- Indices for rapid UI lookups and relational joins
CREATE INDEX IF NOT EXISTS idx_reviews_repo_id ON reviews(repository_id);
CREATE INDEX IF NOT EXISTS idx_review_files_review_id ON review_files(review_id);
CREATE INDEX IF NOT EXISTS idx_findings_review_id ON findings(review_id);
CREATE INDEX IF NOT EXISTS idx_findings_file_id ON findings(file_id);
```

---

## 6. Privacy, Security & Metrics Specification

### Secret Redaction Engine & Security Prompt Directives

Before any diff chunk is passed to the LLM or stored in the database:

1. `redactor.py` scans added/modified lines for:
   - Private keys (`BEGIN RSA PRIVATE KEY`, etc.)
   - Cloud credentials (AWS Access Keys `AKIA...`, GCP service tokens)
   - GitHub/GitLab tokens (`ghp_...`, `glpat_...`)
   - Generic high-entropy strings, passwords, and bearer tokens
2. Masks matching values with `[REDACTED_SECRET]` while preserving surrounding syntax and indentation.
3. **Explicit Specialist Prompt Directive:** The security prompt (`SECURITY_PROMPT` in `llm/prompts.py`) explicitly states:
   > "Any code line containing `[REDACTED_SECRET]` indicates a confirmed hardcoded credential scrubbed prior to transmission. You MUST generate a finding with category 'security', severity 'critical', titled 'Hardcoded Secret Detected', and recommend extracting credentials into environment variables or secrets managers."

### Privacy-Preserving Structured Metrics (`pr_reviewer.metrics`)

Emits one structured JSON line per operation:

```json
{
  "timestamp": "2026-11-16T17:30:00.000Z",
  "operation": "review_run",
  "review_id": "c1f7a6b2-...",
  "source_type": "github_pr",
  "files_count": 4,
  "additions": 142,
  "deletions": 28,
  "duration_ms": 1420.5,
  "llm_calls": 3,
  "llm_retries": 0,
  "llm_failures": 0,
  "findings_count": 6,
  "outcome": "ok"
}
```

**Strict Privacy Guarantee:** No repository source code, diff text, prompt contents, or credentials are ever written to standard logs or metric streams.

---

## 7. Phased Implementation Breakdown

### Phase 0: Workspace Scaffolding, Tooling & Quality Harness

- **Goal:** Set up the monorepo workspace, root scripts, Python 3.13 uv project, React 19 web package, and quality gates matching `study-tutor`.
- **Files:**
  - `package.json` (scripts: `setup`, `dev`, `build`, `test`, `lint`, `typecheck`, `api-types`, `db:reset`, `demo`, `demo:fake`)
  - `pnpm-workspace.yaml`, `.gitignore`, `.editorconfig`
  - `apps/api/pyproject.toml` (FastAPI, LangGraph, aiosqlite, chromadb, pydantic-settings, ruff, mypy; defines `[project.scripts] pr-reviewer = "pr_reviewer.cli.main:main"`)
  - `apps/api/package.json`
  - `packages/api-types/package.json`
  - `apps/web/package.json` (React 19, Vite, Tailwind v4, TanStack Query)
- **Validation:**
  - `pnpm run setup` succeeds cleanly.
  - `pnpm lint` (`ruff` + `oxlint`) and `pnpm typecheck` (`mypy --strict` + `tsc`) exit with 0 errors.

### Phase 1: Git Diff Parser, Security Masking & Fixtures

- **Goal:** Deterministic parsing of unified diffs into file hunks and line ranges with automatic secret redaction, binary filtering, and line interval mapping.
- **Files:**
  - `apps/api/src/pr_reviewer/diff/parser.py`: Unified diff hunk parser, enclosing scope header extractor, and modified line interval tracker (`set[tuple[int, int]]`).
  - `apps/api/src/pr_reviewer/diff/redactor.py`: Secret scrubbing engine.
  - `apps/api/src/pr_reviewer/diff/filters.py`: Binary, lockfile, and oversized file filter (enforces `REVIEWER_MAX_DIFF_SIZE_KB`).
  - `apps/api/src/pr_reviewer/diff/schemas.py`: Pydantic models for `FileDiff`, `Hunk`, `DiffSummary`.
  - `apps/api/tests/fixtures/`: Real diff fixtures (`clean.diff`, `security_leak.diff`, `binary_only.diff`, `empty.diff`, `malformed_hunks.diff`, `oversized.diff`).
  - `apps/api/tests/test_diff_parser.py`: Unit tests including `test_malformed_diff_recovery` and `test_enclosing_scope_extracted`.
  - `apps/api/tests/test_redactor.py`: Unit tests for regex masking.
- **Validation:**
  - Added and modified lines are mapped to exact line numbers and modified intervals.
  - Secrets are reliably replaced with `[REDACTED_SECRET]`.
  - Empty, binary-only, and malformed diffs are handled gracefully without unhandled exceptions.

### Phase 2: Domain Schemas, LLM Protocol & Deterministic Fake Model

- **Goal:** Establish Pydantic schemas for findings and reports, define `ReviewerModel` protocol, implement fenced prompts with secret calibration, and create `FakeReviewerModel` and `OllamaReviewerModel`.
- **Files:**
  - `apps/api/src/pr_reviewer/schemas/findings.py`: `FindingDraft`, `Finding`, `ReviewSummary`, `Severity`, `FindingCategory`.
  - `apps/api/src/pr_reviewer/llm/protocol.py`: `ReviewerModel` protocol (`review_specialist`, `synthesize_report`).
  - `apps/api/src/pr_reviewer/llm/prompts.py`: Fenced specialist prompts; `SECURITY_PROMPT` instructed on `[REDACTED_SECRET]`.
  - `apps/api/src/pr_reviewer/llm/fake.py`: `FakeReviewerModel` for offline deterministic testing.
  - `apps/api/src/pr_reviewer/llm/ollama.py`: `OllamaReviewerModel` with structured JSON output, timeouts, and retries.
  - `apps/api/src/pr_reviewer/config.py`: `Settings` with `REVIEWER_*` env variables (`REVIEWER_MAX_DIFF_SIZE_KB`, `REVIEWER_LLM_TIMEOUT_SECONDS`).
  - `apps/api/src/pr_reviewer/errors.py`: Domain `AppError` hierarchy (`InvalidDiffError`, `LLMOutputError`, `LLMUnavailableError`, `ReviewNotFoundError`).
  - `apps/api/tests/test_llm_model.py`: Protocol and model tests.
  - `apps/api/tests/test_failures.py`: Implements mandatory failure tests:
    - `test_failure_missing_input`: Nonexistent diff/file yields `InvalidDiffError`.
    - `test_failure_invalid_model_output`: Corrupted model output exhausts retries and raises `LLMOutputError`.
    - `test_failure_timeout`: Timeout triggers cancellation and yields `LLMUnavailableError`.
- **Validation:**
  - Pydantic models reject invalid LLM payloads and trigger structured retries.
  - `FakeReviewerModel` provides instant, deterministic execution for test suites.
  - Failure-path tests pass.

### Phase 3: LangGraph Parallel Review Engine, Location Validation & Deduplication

- **Goal:** Implement the parallel LangGraph review workflow with state checkpointing, location validation, deduplication, and interrupt-driven human approval.
- **Files:**
  - `apps/api/src/pr_reviewer/engine/state.py`: `ReviewerState`.
  - `apps/api/src/pr_reviewer/engine/validator.py`: `LocationValidator` verifying findings fall within modified intervals (`validate_finding_locations`).
  - `apps/api/src/pr_reviewer/engine/nodes.py`: Specialist nodes, location validation node, deduplication node, report synthesis, human gate.
  - `apps/api/src/pr_reviewer/engine/dedup.py`: Location & rule fingerprint deduplicator and severity ranker.
  - `apps/api/src/pr_reviewer/engine/graph.py`: `build_reviewer_graph()` and `compile_reviewer_graph(checkpointer)`.
  - `apps/api/src/pr_reviewer/metrics.py`: Metrics instrumentation.
  - `apps/api/tests/test_validator.py`: `test_location_validation_filters_hallucinated_lines`.
  - `apps/api/tests/test_graph.py`: Parallel execution, interrupt resumption, and `test_graph_termination_bounded_steps`.
- **Validation:**
  - Correctness, Security, and Maintainability nodes run concurrently without race conditions.
  - Findings referencing non-modified lines are filtered or clamped before storage.
  - Graph pauses at `human_approval_gate` via `interrupt()` and cleanly resumes upon receiving command.
  - Graph terminates in bounded steps ($O(N)$ with no cyclic execution).

### Phase 4: CLI Application & Scripted Demos

- **Goal:** Provide a rich CLI interface for local reviews and create `pnpm demo` and `pnpm demo:fake` with simulated process restarts.
- **Files:**
  - `apps/api/src/pr_reviewer/cli/main.py`: CLI commands (`review`, `check-health`, `version`).
  - `apps/api/src/pr_reviewer/cli/formatter.py`: Rich terminal output (tables, markdown render, colored severity tags).
  - `apps/api/src/pr_reviewer/demo.py`: Scripted demo running a full review, simulating a restart, and resuming from disk.
  - `apps/api/sample_data/`: Sample pull request diffs.
  - `apps/api/tests/test_cli.py`: Automated CLI tests.
- **Validation:**
  - `pnpm demo:fake` runs successfully out of the box with zero external dependencies.
  - Resumption after process restart produces identical state and findings.

### Phase 5: FastAPI Backend, Relational Persistence & SSE Streaming

- **Goal:** Production-grade REST API with SQLite database, review session lifecycle management, per-review concurrency lock, and Server-Sent Events (SSE) for streaming analysis progress.
- **Files:**
  - `apps/api/src/pr_reviewer/db/schema.sql`: DDL with `PRAGMA foreign_keys = ON;` and indices.
  - `apps/api/src/pr_reviewer/db/database.py`: Connection factory ensuring foreign key enforcement.
  - `apps/api/src/pr_reviewer/db/repositories.py`: Data access methods.
  - `apps/api/src/pr_reviewer/schemas/review.py`: `ReviewCreate`, `ReviewView`, `ReviewAdvanceCommand`.
  - `apps/api/src/pr_reviewer/service.py`: `ReviewerService` with per-review `asyncio.Lock` rejecting overlapping commands with HTTP 409.
  - `apps/api/src/pr_reviewer/api/app.py`: FastAPI app factory, CORS, error envelope handler.
  - `apps/api/src/pr_reviewer/api/routes/health.py`, `reviews.py`, `stream.py`.
  - `apps/api/tests/test_api_reviews.py`: Full API route and SSE tests.
  - `apps/api/tests/test_docs.py`: Contract tests enforcing that every graph node, setting, and endpoint is documented.
- **Validation:**
  - SSE streams analysis events (`node_start`, `finding_discovered`, `awaiting_approval`, `completed`).
  - Overlapping concurrent commands return HTTP 409 Conflict.
  - `test_docs.py` passes.

### Phase 6: ChromaDB Guideline Store & Static Analysis Corroboration

- **Goal:** Store team coding standards in ChromaDB and run Ruff / Bandit with capability detection and fallback temp staging to corroborate LLM findings.
- **Files:**
  - `apps/api/src/pr_reviewer/guidelines/store.py` & `parser.py`: ChromaDB guideline collection with `nomic-embed-text`.
  - `apps/api/src/pr_reviewer/static_analysis/runner.py`: Runner with `shutil.which()` capability discovery and `tempfile.TemporaryDirectory` scratch staging for standalone diffs.
  - `apps/api/src/pr_reviewer/static_analysis/correlator.py`: Cross-correlation engine linking linter alerts to findings.
  - `apps/api/src/pr_reviewer/api/routes/guidelines.py`.
  - `apps/api/tests/test_failures.py`: Includes `test_failure_tool_failure` (missing/crashing static tool logs notice and gracefully degrades).
  - `apps/api/tests/test_guidelines.py` & `test_static_analysis.py`.
- **Validation:**
  - Missing static tools on the host do not crash the review pipeline.
  - Guidelines relevant to modified files are embedded, retrieved, and incorporated into prompt context.
  - Corroborated findings receive upgraded confidence ratings in the final report.

### Phase 7: GitHub PR Integration with Human Approval Barrier

- **Goal:** Fetch pull requests directly from GitHub REST API and post review comments strictly after human approval.
- **Files:**
  - `apps/api/src/pr_reviewer/github/client.py`: Async GitHub client handling authentication, diff fetching, and rate-limit backoff (`GitHubRateLimitError`).
  - `apps/api/src/pr_reviewer/github/poster.py`: Line-level review comment formatter and publisher.
  - `apps/api/src/pr_reviewer/api/routes/github.py`.
  - `apps/api/tests/test_github_integration.py`: Mocked HTTP tests (success, 401 unauthorized, 403 rate-limited, 404 not found).
- **Validation:**
  - GitHub fetching operates with minimal read-only permissions.
  - No comments or reviews are posted to GitHub without explicit approval through the graph interrupt.

### Phase 8: React 19 Web UI & OpenAPI Client Types

- **Goal:** Accessible, modern web interface with diff viewer, inline findings, severity filters, and approval workflows.
- **Files:**
  - `packages/api-types/`: Generated OpenAPI types via `pnpm api-types`.
  - `apps/web/src/api/client.ts` & `apps/web/src/api/sse.ts`.
  - `apps/web/src/components/ui/` (Card, Badge, Button, Modal, Alert).
  - `apps/web/src/features/dashboard/ReviewDashboardPage.tsx`.
  - `apps/web/src/features/review/ReviewView.tsx`, `DiffViewer.tsx`, `FindingCard.tsx`, `ApprovalModal.tsx`.
  - `apps/web/src/features/guidelines/GuidelinesPage.tsx`.
  - `apps/web/src/test/`: MSW test suite and Vitest component specs.
- **Validation:**
  - Real-time SSE updates reflect parallel node progress dynamically.
  - Full keyboard accessibility and WCAG contrast compliance.
  - Vitest test suite passes with MSW mocks.

### Phase 9: End-to-End Verification, Documentation & Evaluation Note

- **Goal:** Complete project documentation, conduct real-model evaluation benchmarks on Ollama, and verify clean installation.
- **Deliverables:**
  - `README.md`: Prerequisites, quick start, pnpm commands table, sample I/O, configuration table, architecture summary.
  - `docs/architecture.md`: Full Mermaid diagrams, node tables, sequence diagrams, isolation model.
  - `docs/evaluation.md`: Benchmark note detailing real `qwen2.5-coder:7b` Ollama runs, measuring latency, LLM call counts, retries, and false positive rates.
  - Verification of `pnpm test`, `pnpm lint`, `pnpm typecheck`, `pnpm demo:fake`, and `pnpm demo`.
- **Validation:**
  - `test_docs.py` passes without discrepancies.
  - A clean repository clone runs `pnpm run setup && pnpm demo:fake` seamlessly.

---

## 8. Definition of Done & Acceptance Criteria

1. **Location Accuracy:** Every reported finding references an actual changed file and valid line number within the diff, strictly validated by `LocationValidator`.
2. **Graceful Degenerate Case Handling:** Empty diffs, binary-only diffs, and malformed patches are handled gracefully with clear diagnostic messages.
3. **Strict Zero-Posting Without Approval:** No comments, reviews, or external mutations are executed without explicit human approval via `ReviewAdvanceCommand`.
4. **Resilience & Resumption:** Process restarts preserve review state; resumed sessions restore findings and pending approvals from SQLite checkpoints.
5. **Privacy Enforcement:** All credentials, private keys, and secrets are redacted prior to LLM processing; zero code or secrets appear in execution logs.
6. **Mandated Failure-Path Coverage:** All 4 failure paths (_missing input, tool failure, invalid model output, timeout_) and graph termination proofs are covered by automated tests.
7. **Documentation & Verifiability:** `README.md` documents setup, configuration, and sample runs; `docs/architecture.md` documents all graph nodes; `test_docs.py` asserts documentation accuracy.
