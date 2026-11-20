# AI Pull Request Reviewer — Phased Implementation Plan (v1.2)

- **Project:** AI Pull Request Reviewer (Project 07)
- **Source Specification:** `/home/sujal/Downloads/LangChain_LangGraph_10_Projects_FINAL/07_pr_reviewer.pdf`
- **Architectural Benchmark & Precedent:** `/home/sujal/programming/personal/study-tutor`
- **Date:** 2026-11-20 (v1.1: 2026-11-16)
- **Status:** v1.2 — Phase 8/9 re-planned after pre-implementation review; adds Phases 7.5a (security & privacy hardening) and 7.5b (UI contract). See §9 for the revision log.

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
  CLI -- "in-process" --> Graph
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
│   │   ├── eval/
│   │   │   └── labels.yaml            # Ground-truth expected findings per sample diff (Phase 9)
│   │   ├── scripts/
│   │   │   ├── setup.py               # Automated environment & DB setup
│   │   │   ├── reset_db.py            # Reset database & vector storage
│   │   │   └── evaluate.py            # Real-model evaluation harness (Phase 9)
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
│   │   │       │   ├── security.py    # Host/Origin guard, session token, body-size limit (Phase 7.5a)
│   │   │       │   ├── routes/
│   │   │       │   │   ├── health.py
│   │   │       │   │   ├── reviews.py # POST/GET/list reviews, POST advance, GET files, PATCH finding
│   │   │       │   │   ├── stream.py  # SSE event streaming
│   │   │       │   │   ├── github.py
│   │   │       │   │   └── guidelines.py
│   │   │       ├── main.py            # create_app factory entry for uvicorn
│   │   │       ├── openapi.py         # Dumps app.openapi() for packages/api-types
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
│   │       ├── test_cli.py
│   │       ├── test_metrics.py        # v1.2: extended with service-level wiring tests
│   │       ├── test_db.py             # v1.2: schema version gate
│   │       ├── test_security.py       # v1.2 (Phase 7.5a)
│   │       ├── test_privacy.py        # v1.2 (Phase 7.5a)
│   │       ├── test_service.py        # v1.2 (Phase 7.5b) restart recovery
│   │       ├── test_stream.py         # v1.2 (Phase 7.5b)
│   │       ├── test_openapi.py        # v1.2 (Phase 7.5b) drift guard
│   │       └── test_docs.py           # Asserts architecture.md & README coverage
│   └── web/
│       ├── package.json
│       ├── vite.config.ts
│       ├── tsconfig.json
│       ├── .oxlintrc.json             # Copied from study-tutor (react + hooks plugins)
│       ├── playwright.config.ts       # v1.2: webServer boots fake-model API + vite preview
│       ├── e2e/approve-flow.spec.ts   # v1.2: E2E approve flow + axe
│       └── src/                       # Mirrors study-tutor/apps/web/src
│           ├── api/                   # Typed client & SSE consumer
│           │   ├── http.ts            # apiFetch, ApiError, toApiError({detail, code}) + http.test.ts
│           │   ├── client.ts          # Typed endpoint functions over api-types `paths`
│           │   ├── types.ts           # Aliases over api-types incl. ReviewStreamEvent union
│           │   └── sse.ts             # fetch+reader SSE parser with reconnect + sse.test.ts
│           ├── app/
│           │   ├── routes.tsx         # createBrowserRouter route map
│           │   ├── Layout.tsx         # Nav, skip link, <main id="main">
│           │   ├── NotFoundPage.tsx
│           │   ├── queryClient.ts     # No retry on 4xx; mutations never retry
│           │   └── queryKeys.ts
│           ├── components/
│           │   ├── Markdown.tsx       # Hardened react-markdown wrapper (single render path)
│           │   └── ui/                # Accessible UI kit (WCAG 2.2 AA)
│           │       ├── Alert.tsx
│           │       ├── Badge.tsx
│           │       ├── Button.tsx
│           │       ├── Card.tsx
│           │       ├── ConfirmDialog.tsx  # Native <dialog>, Esc handling, pending lock
│           │       ├── TextArea.tsx
│           │       └── TextField.tsx
│           ├── lib/                   # focus.ts, format.ts, labels.ts
│           ├── features/
│           │   ├── dashboard/         # Review history + new-review entry
│           │   │   ├── ReviewDashboardPage.tsx
│           │   │   ├── ReviewList.tsx
│           │   │   └── NewReviewForm.tsx  # Paste/upload diff tab + GitHub PR URL tab
│           │   ├── review/            # Detailed report, diff viewer, findings, approval
│           │   │   ├── ReviewPage.tsx
│           │   │   ├── useReviewStream.ts
│           │   │   ├── NodeProgress.tsx
│           │   │   ├── DiffViewer.tsx
│           │   │   ├── FindingCard.tsx
│           │   │   ├── SeverityFilter.tsx
│           │   │   └── ApprovalModal.tsx
│           │   └── guidelines/
│           │       └── GuidelinesPage.tsx
│           └── test/                  # server.ts, handlers.ts, fixtures.ts, render.tsx, sse.ts, axe.ts
├── packages/
│   └── api-types/                     # TypeScript definitions from openapi.json
│       ├── package.json
│       ├── openapi.json
│       └── src/schema.d.ts
├── .github/workflows/ci.yml           # v1.2 (Phase 9)
├── scripts/
│   └── verify-clean.sh                # Clean-clone verification gate (Phase 9)
├── docs/
│   ├── architecture.md               # Mermaid diagrams, node tables, privacy model
│   ├── evaluation.md                 # Real-model latency, accuracy, and retry logs
│   ├── eval-results.json             # Aggregate evaluation output (no diff text)
│   ├── graph.svg / graph.png         # Rendered DAG
│   ├── screenshots/                  # Optional UI screenshots (Phase 9)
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
    raw_diff: str                                # v1.2: ALWAYS the fully redacted diff (see §6) — never raw text
    github_target: dict[str, Any] | None         # v1.2: {owner, repo, pull_number, head_sha}, server-resolved, github_pr only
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
    approved_actions: list[str]                  # v1.2: values of ExternalAction enum: "export_markdown" | "post_github"
    approval_feedback: str | None                # v1.2: persisted, surfaced in ReviewView
    modified_summary: dict[str, Any] | None      # Present when action == "modify"; v1.2: persisted in place of review_summary
    excluded_fingerprints: list[str]             # v1.2: fingerprints of findings dismissed in the UI; post_or_export skips them
    external_action_results: list[dict[str, Any]]  # v1.2: persisted to reviews.action_results_json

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

1. **`ingest_diff`**: Reads diff from file, git CLI, or GitHub API. _(v1.2)_ Callers redact the diff **before** building the graph input state, because LangGraph checkpoints the input at step −1. `ingest_diff` re-applies `redact_secrets` to every line type (added, removed, **and context**) as defence in depth, including diffs it fetches from GitHub.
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
12. **`post_or_export`**: Executes approved side effects (e.g., outputs formatted markdown to disk or calls GitHub API to create review comments). _(v1.2)_ `post_github` runs only when `source_type == "github_pr"`, posts only to the server-stored `github_target` (never re-parsed from `repo_path_or_url`), excludes findings whose fingerprint is in `excluded_fingerprints`, re-applies `redact_secrets` to every outgoing body, and rejects unknown actions instead of reporting them as `completed`.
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
    status TEXT NOT NULL CHECK(status IN ('pending', 'analyzing', 'awaiting_approval', 'completed', 'rejected', 'failed')),  -- v1.2: + 'rejected'
    raw_diff_hash TEXT NOT NULL,
    summary_markdown TEXT,
    risk_score TEXT,
    summary_json TEXT,
    -- v1.2: server-resolved GitHub target (github_pr only); post_or_export posts ONLY here
    github_owner TEXT,
    github_repo TEXT,
    github_pull_number INTEGER,
    github_head_sha TEXT,
    -- v1.2: approval outcome surfaced to the UI
    approval_status TEXT CHECK(approval_status IN ('pending', 'approved', 'rejected', 'modified')),
    approved_actions_json TEXT,
    approval_feedback TEXT,
    action_results_json TEXT,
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
    patch_summary TEXT,
    hunks_json TEXT            -- v1.2: REDACTED hunks with old/new line numbers, served by GET /api/reviews/{id}/files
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
CREATE INDEX IF NOT EXISTS idx_reviews_status_created ON reviews(status, created_at);  -- v1.2: dashboard filter + cursor
```

**Schema versioning (v1.2):** Every table uses `CREATE TABLE IF NOT EXISTS`, so the new columns and the widened `status` CHECK will not apply to an existing `data/reviewer.db`. `database.py` reads `PRAGMA user_version` **before** running `executescript`:

- `user_version == 0` with no `reviews` table (fresh or temp test DB): run the DDL, then set `user_version = 2`.
- `user_version == 0` with a `reviews` table (pre-v1.2 DB): raise a clear `AppError` ("database predates schema v2, run `pnpm db:reset`").
- `user_version == 2`: proceed.

`scripts/setup.py` and `scripts/reset_db.py` create v2 databases through the same code path. `reset_db.py` must not delete `data/.session-token`. No migration framework is introduced: this is a local, single-user tool and `db:reset` is already a documented command.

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
   - _(v1.2)_ Redaction applies to **all** hunk lines, including unchanged context lines (` ` prefix). Before v1.2, only `+`/`-` lines were scrubbed, so a secret in context reached the LLM.
   - _(v1.2)_ The redacted diff is the only diff that enters graph state. Every entry point (`ReviewerService._run_review`, CLI `review`/`resume`, `demo.run_demo`) redacts **before** building the input state, because LangGraph checkpoints the input itself. `data/checkpoints.db` (and `demo_checkpoints.db`) therefore never holds raw diff text, and the static-analysis temp staging also receives redacted content. Trade-off: Bandit's own hardcoded-password rules may not fire on masked values. This is acceptable because the security specialist is calibrated on `[REDACTED_SECRET]` (item 3).
   - _(v1.2)_ LLM output fields (`description`, `suggestion`, `code_snippet`, `summary_markdown`) pass through `redact_secrets` again before persistence, SSE emission, and GitHub posting.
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

**Wiring (v1.2):** Before v1.2, `track_review_metrics` and `record_llm_retry`/`record_llm_failure`/`record_outcome` were called only from `tests/test_metrics.py`, so no metric line was ever emitted. Phase 7.5a wires them in:

- `track_review_metrics` wraps `ReviewerService._run_review` (`operation="review_run"`), `ReviewerService.advance_review` (`operation="review_resume"`, because `post_or_export`/`finish` execute there), the CLI `review` command, and `demo.run_demo`.
- `record_outcome("failed")` is called explicitly in the `except` blocks of `_run_review` and `advance_review`, which currently swallow exceptions.
- The Ollama retry loop in `llm/ollama.py` calls `record_llm_retry`/`record_llm_failure`.
- `record_outcome` is called at `finish`, `empty_diff_report`, and every error exit.

### Local API Threat Model & Browser Boundary (v1.2)

The API is a single-user local tool bound to `127.0.0.1`. Once a browser UI exists, the "approve & post" button becomes the only barrier between a web page and the server-side GitHub token. The following controls are therefore mandatory (implemented in Phase 7.5a, verified in Phases 7.5a and 8; items marked _[optional]_ may be deferred):

1. **Host validation:** `TrustedHostMiddleware(allowed_hosts=settings.allowed_hosts)` (default `["localhost", "127.0.0.1"]`; tests add `test`/`testserver`) defeats DNS rebinding, because a rebinding page is same-origin from the browser's view and CORS does not apply.
2. **Origin and fetch-metadata check (all `/api` routes except `GET /api/health`):**
   - Reject with 403 when `Sec-Fetch-Site` is `cross-site` or `same-site`. Modern browsers always send it, so this also covers proxied GETs such as `/stream` that carry no `Origin`.
   - Reject non-GET requests whose `Origin` is present and not in `REVIEWER_CORS_ORIGINS`.
   - Non-browser HTTP clients (tests, `curl`) send neither header and are gated by the session token alone. The CLI and demo run in-process and do not use HTTP.
   - CORS uses `allow_credentials=False`, explicit `allow_methods=["GET","POST","PATCH","DELETE"]`, and `allow_headers=["Content-Type","X-Reviewer-Session","Last-Event-ID"]`. Default origins cover the Vite dev (`5173`) and preview (`4173`) ports on both `localhost` and `127.0.0.1`.
3. **Per-process session token:**
   - Resolved in the FastAPI `lifespan` (never in `create_app`, which `openapi.py` also calls). Order: `REVIEWER_SESSION_TOKEN` if set; else reuse an existing `data/.session-token`; else generate `secrets.token_urlsafe(32)` and write it with mode `0600`. Reuse keeps the token stable across `uvicorn --reload` and `db:reset`.
   - The Vite `server.proxy` and `preview.proxy` read the file **inside each `proxyReq` handler** (not at config load, since the API may start after Vite under `pnpm dev`) and set `X-Reviewer-Session`. The token therefore never reaches browser JavaScript. The proxy leaves the browser's `Origin` and `Sec-Fetch-*` headers untouched, so check 2 still applies to proxied requests.
   - All `/api` routes except `GET /api/health` and `GET /api/meta` require the header and compare it with `secrets.compare_digest`. Missing or bad tokens receive 403 `{code: "forbidden"}`.
4. **The GitHub token never enters the browser:**
   - It is read only from `REVIEWER_GITHUB_TOKEN` on the server.
   - `apps/web` never sends an `Authorization` header and never touches `localStorage` or `sessionStorage` for credentials. A lint/CI grep enforces this.
   - `GET /api/meta` exposes only `{token_configured: bool, max_diff_size_kb, guideline_max_chars, max_guidelines_per_review}`.
5. **No filesystem inputs over HTTP:**
   - The HTTP `ReviewCreate` has no `repo_path_or_url` field and accepts only `source_type: "local_diff"`. `git_range` and local repo paths are CLI-only. GitHub reviews use `POST /api/github/reviews`.
   - GitHub `owner`/`repo` (whether given explicitly or parsed from `pr_url`) must match `^[A-Za-z0-9_.-]{1,100}$` and must not be `.`/`..`. `pull_number` must be a positive int.
6. **Size limits:**
   - A request-body middleware rejects requests over `REVIEWER_MAX_DIFF_SIZE_KB + 64 KB` with 413 before buffering.
   - `GuidelineCreate.content` has `max_length = 100_000`. `ReviewCreate.guidelines` is capped at 20 items × 10 000 chars.
7. _[optional]_ **Bounded concurrency:**
   - An `asyncio.Semaphore(REVIEWER_MAX_CONCURRENT_REVIEWS=2)` gates analyses.
   - SSE subscribers are capped at 4 per review.
   - Per-review event history is capped at 500 events and evicted, along with its `asyncio.Lock`, 10 minutes after a terminal event.
8. **Error hygiene:**
   - Upstream response bodies (`resp.text` from GitHub) and `str(exc)` are never placed in `AppError.detail`, SSE `ErrorEvent`, graph `state.error` (set by `ingest_diff` and rendered into the persisted summary), or `external_action_results`. These carry a fixed message plus `code`; the full exception is logged server-side only.
   - 422 responses return `{detail: str, code: "validation_error", errors: [{loc, msg}]}` with no file paths or Python reprs.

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

### Phase 7.5a: Security & Privacy Hardening (v1.2, prerequisite for Phase 8)

- **Goal:** Close every security/privacy gap a browser UI would expose (§6 "Local API Threat Model"). Items marked **[mandatory]** are non-negotiable; items marked _[optional]_ may be deferred for this single-user learning project without blocking Phase 8.
- **Entry criteria:** Phase 7 committed and merged with the full API suite green and ruff/mypy clean. The committed tree must pass `ruff format --check` (at v1.2 authoring time the committed `api/app.py`/`api/deps.py` did not; the Phase 7 commit must include that formatting).
- **Work items:**
  1. **[mandatory] Settings & browser boundary.**
     - New `Settings` fields: `allowed_hosts: list[str] = ["localhost", "127.0.0.1"]`, `session_token: str | None = None`, `session_token_path: Path = data/.session-token` (tests point it at `tmp_path`), `max_concurrent_reviews: int = 2`.
     - New `api/security.py`:
       - `TrustedHostMiddleware(allowed_hosts=settings.allowed_hosts)`.
       - An Origin/fetch-metadata guard applied to every `/api` request except `GET /api/health`. It rejects with 403 when `Sec-Fetch-Site` is `cross-site` or `same-site`, or when a non-GET request carries an `Origin` not in `cors_origins`.
       - A session-token dependency that compares `X-Reviewer-Session` with `secrets.compare_digest`.
       - A body-size middleware that checks `Content-Length` and also counts streamed bytes.
     - Token lifecycle:
       - Resolved in the FastAPI **`lifespan`**, not `create_app`, because `pr_reviewer/openapi.py` calls `create_app()` and must not write files.
       - Order: `settings.session_token` if set; else the existing `data/.session-token` file is **reused**, so `uvicorn --reload` and `db:reset` don't invalidate a running Vite proxy; else a new `secrets.token_urlsafe(32)` written with mode `0600`.
       - `scripts/reset_db.py` must preserve `.session-token`.
     - CORS:
       - `allow_credentials=False`, `allow_methods=["GET","POST","PATCH","DELETE"]`, `allow_headers=["Content-Type","X-Reviewer-Session","Last-Event-ID"]`.
       - Default `cors_origins` gains `http://127.0.0.1:5173`, `http://localhost:4173`, and `http://127.0.0.1:4173` (the `vite preview` port).
     - New `GET /api/meta` → `{token_configured: bool, max_diff_size_kb: int, guideline_max_chars: int, max_guidelines_per_review: int}`, which Phase 8 uses for client-side checks. This replaces the v1.2-draft `/api/github/status`.
     - **Test harness migration:**
       - `tests/conftest.py` builds settings with `allowed_hosts=[…defaults, "test", "testserver"]` and `session_token="test-token"`.
       - A shared `api_client` fixture sets `headers={"X-Reviewer-Session": "test-token"}`.
       - Every existing `httpx.AsyncClient(base_url="http://test")` / `TestClient` in `test_api_reviews.py`, `test_guidelines.py`, `test_github_integration.py`, and `conftest.py` moves to that fixture. The full pre-existing suite must stay green unchanged in assertions.
  2. **[mandatory] HTTP never accepts filesystem paths.**
     - `ReviewCreate` (HTTP) drops `repo_path_or_url` and restricts `source_type` to `Literal["local_diff"]`. `git_range` stays CLI-only.
     - GitHub reviews are created only via `POST /api/github/reviews`.
     - The service passes `repo_path_or_url=None` for HTTP local diffs, so `static_analysis/runner.py` always uses temp staging for HTTP-originated reviews.
  3. **[mandatory] GitHub target binding.**
     - `GitHubReviewCreate` validates `owner`/`repo` against `^[A-Za-z0-9_.-]{1,100}$` (not `.`/`..`) and `pull_number > 0`. **The same validator is applied to values parsed from `pr_url`** (`schemas/github.py` currently matches `[^/]+`).
     - At creation the service resolves and persists `github_owner/repo/pull_number/head_sha` (head SHA from `GitHubClient.get_pull_request`) and puts the same dict into `ReviewerState.github_target`.
     - The HTTP and GitHub paths share an internal `ReviewerService._create_review(source_type, raw_diff, github_target, title, guidelines)`. `create_and_start_github_review` no longer builds a `ReviewCreate(source_type="github_pr", repo_path_or_url=…)`, which the narrowed HTTP schema would reject.
     - `ingest_diff`'s GitHub fetch branch reads `state["github_target"]`, not `parse_github_target(repo_path_or_url)`.
     - `post_or_export` posts only to `state["github_target"]`, and only when `source_type == "github_pr"`. It never calls `parse_github_target(repo_path_or_url)`. Otherwise it records `{action: "post_github", status: "skipped", code: "not_a_github_review"}`.
  4. **[mandatory] Typed actions.**
     - `ExternalAction = Literal["export_markdown", "post_github"]`.
     - `ReviewAdvanceCommand.approved_actions: list[ExternalAction]` (unknown → 422).
     - `modified_summary: ReviewSummary | None`.
     - `post_or_export`'s catch-all `else` branch, which marked unknown actions `completed`, is removed.
  5. **[mandatory] Redaction completeness (§6).**
     - The parser redacts context lines.
     - **Line-count-preserving redaction:** add `redact_diff_text(diff: str) -> tuple[str, bool]` to `diff/redactor.py`. It applies the parser's per-line private-key state machine (the `in_private_key` logic in `diff/parser.py`), so each input line maps to exactly one output line, and it covers context lines. Do **not** run `redact_secrets` on the whole diff: `_PRIVATE_KEY_BLOCK_PATTERN` (`[\s\S]*?`) collapses a multi-line key into one line and shifts hunk line numbers. The existing `redact_diff_lines` has the same flaw (it joins, redacts, then splits) and is reimplemented on top of `redact_diff_text`.
     - **The diff is redacted with `redact_diff_text` at every graph entry point before the input state is built:** `ReviewerService._run_review` (HTTP, including GitHub-fetched diffs), CLI `review`/`resume` in `cli/main.py`, and `demo.run_demo`. LangGraph checkpoints the input state (step −1) before any node runs, so redacting inside `ingest_diff` alone is insufficient. `ingest_diff` keeps its own redaction as defence in depth for diffs it fetches.
     - LLM output fields are re-redacted before persistence, SSE, and posting.
  6. **[mandatory] Error hygiene (§6 item 8).**
     - GitHub client: no `resp.text` in `AppError.detail`.
     - `ingest_diff` (`state.error.detail`) and `post_or_export` (`external_action_results.details`) use fixed messages + `code`, never `str(exc)`.
     - `ErrorEvent.detail` follows the same rule.
     - The 422 handler returns `{detail, code: "validation_error", errors: [{loc, msg}]}`.
  7. **[mandatory] Size limits (§6 item 6).**
  8. _[optional]_ **Bounded concurrency (§6 item 7):** analysis semaphore, SSE subscriber cap, history/lock eviction.
  9. **[mandatory] Metrics wiring (§6 "Wiring").**
  10. **[mandatory] Schema version gate (§5)**, plus `.env.example` additions: `REVIEWER_SESSION_TOKEN` (optional), `REVIEWER_ALLOWED_HOSTS`, `REVIEWER_MAX_CONCURRENT_REVIEWS`.
- **Tests:**
  - `test_security.py`:
    - foreign `Host` → 400;
    - foreign `Origin` on `POST /advance` → 403;
    - `Sec-Fetch-Site: cross-site` GET `/stream` → 403;
    - missing or bad session token → 403;
    - `text/plain` cross-origin POST rejected;
    - oversized body → 413 (both with `Content-Length` and chunked);
    - guideline over the limit → 422;
    - the 422 body contains no filesystem paths or `Traceback`;
    - `create_app()` writes no token file (lifespan only);
    - an existing token file is reused across app restarts.
  - `test_api_reviews.py`:
    - `POST /api/reviews` with `repo_path_or_url="/etc"` or `source_type="git_range"` → 422;
    - an unknown `approved_actions` value → 422.
  - `test_github_integration.py`:
    - `owner="../x"` and `pr_url="https://github.com/../x/pull/1"` → 422;
    - a `local_diff` review approved with `post_github` → no HTTP call, `skipped`/`not_a_github_review`;
    - posting uses `github_target` even if `repo_path_or_url` is tampered in state;
    - upstream error bodies never appear in `detail`.
  - `test_privacy.py`:
    - `redact_diff_text` preserves line count; a 3-line private key on added lines leaves every parsed hunk line number unchanged.
    - A secret placed on an **added**, a **removed**, and a **context** line never appears in:
    - any API response body;
    - any SSE frame;
    - **any row of every table in `checkpoints.db`** (decode all blobs and grep);
    - the `FakeReviewerModel` prompt log;
    - for the CLI and demo paths, `demo_checkpoints.db`.
  - `test_metrics.py`:
    - an HTTP fake-model run emits one `review_run` line with `llm_calls > 0`;
    - approving it emits one `review_resume` line with `outcome == "ok"`;
    - a forced exception in `_run_review` yields `outcome == "failed"`;
    - no line contains diff text.
  - `test_db.py`:
    - fresh DB → `user_version == 2`;
    - a pre-v1.2 DB (tables present, `user_version == 0`) → clear `AppError` mentioning `pnpm db:reset`.
- **Validation:** `pnpm test:api`, `pnpm lint:api`, and `pnpm typecheck:api` are green.

### Phase 7.5b: UI Contract (v1.2, prerequisite for Phase 8)

- **Goal:** Add every endpoint, field, and event Phase 8 needs, so that Phase 8 is frontend-only.
- **Entry criteria:** Phase 7.5a merged.
- **Work items:**
  1. **Diff data endpoint.**
     - Persist the redacted parsed hunks into `review_files.hunks_json`.
     - `GET /api/reviews/{id}/files` → `list[ReviewFileView]`, where each view has `{id, filename, status, additions, deletions, hunks: [{header, scope, lines: [{kind: "add"|"del"|"ctx", old_no, new_no, text}]}]}`.
  2. **Finding triage.**
     - `PATCH /api/reviews/{id}/findings/{finding_id}` with body `{status: "open"|"accepted"|"dismissed"}`.
     - `FindingRepository.update_finding_status` is changed to `UPDATE … WHERE id = ? AND review_id = ?` and returns the affected row count. Zero rows → 404 `finding_not_found`. A review not in `awaiting_approval` → 400 `invalid_state`.
     - **Exclusion mechanism:** `deduplicated_findings` in graph state carry no id or status, so `ReviewerService.advance_review` loads the `dedupe_fingerprint`s of dismissed findings from `reviewer.db` and adds them to the resume payload as `excluded_fingerprints`. `human_approval_gate` stores this in state. `post_or_export` drops any finding whose `schemas.findings.compute_fingerprint(category, file_path, line_start, title)` is in that set before posting or exporting. The fingerprint is computed on the state values exactly as `Finding.from_draft` does, **before** any output re-redaction, so it matches the persisted `dedupe_fingerprint`.
  3. **Approval outcome.**
     - Persist `approval_status`, `approved_actions_json`, `approval_feedback`, and `action_results_json`.
     - When `action == "modify"`, persist the **modified** summary (`summary_json`/`summary_markdown`), not the original `review_summary`.
     - Rejected → `status = "rejected"`. Widen the `ReviewStatus` Literal in `schemas/review.py` to match the §5 CHECK.
     - `ReviewView` gains `approval_status`, `approved_actions`, `approval_feedback`, `action_results`, and `github_target`.
     - `CompletedEvent` carries `approval_status` and `action_results`.
  4. **SSE contract.**
     - **Mechanism:** `_run_review` and `advance_review` call `graph.astream(..., stream_mode=["updates", "tasks"])`.
       - A `tasks` **start** payload emits `NodeStartEvent(node=name)` and records `time.monotonic()` keyed by task id.
       - The matching `tasks` **result** payload emits `NodeEndEvent(node, duration_ms)`.
       - `updates` payloads drive `finding_discovered`, `awaiting_approval`, and the DB writes.
       - Task `input`/`result` contents are **never** forwarded (they contain diff text).
       - The `__interrupt__` pseudo-node is ignored.
       - A `tasks` result with non-empty `interrupts` (the paused `human_approval_gate`) emits **no** `node_end`.
       - A `tasks` result with a non-null `error` emits `ErrorEvent` (fixed message + code), not `node_end`.
       - `human_approval_gate` re-executes on resume, so it gets a second `node_start` and its only `node_end` after resume.
       - The hand-coded `NodeStartEvent` emits in `service.py` are deleted.
     - **Event ids** are `"{boot_id}:{seq}"`. `boot_id` is a random per-process value and `seq` is a per-review monotonic int.
       - `GET /{id}/stream` honours `Last-Event-ID`. If its `boot_id` matches, replay only greater `seq`. If it differs (server restarted), replay everything available.
       - If there is no in-memory history (after a restart), the first frame is a `SnapshotEvent` (`event: "snapshot"`, `status`, `approval_status`) built from `reviewer.db`, so the client refetches.
     - **Startup recovery:** in `ReviewerService.initialize`, reviews left in `pending`/`analyzing` (no live task after restart) are marked `failed` with code `interrupted_by_restart`. `awaiting_approval` reviews are resumable from checkpoints and stay as they are.
     - Send a `: ping` comment every 15 s.
     - Close the stream after a terminal event (`completed`, `error`) or after a `snapshot` whose status is terminal. `awaiting_approval` is non-terminal. Remove the 30 s idle close.
     - `finding_discovered` is emitted after persistence and carries the persisted `Finding` (with `id`).
     - A non-existent review → JSON 404 **before** the `StreamingResponse` is built.
  5. **OpenAPI completeness.**
     - Inside `create_app`, override `app.openapi` with a function that calls `get_openapi(...)` and then injects `ReviewStreamEvent` (discriminated union on `event`, including `NodeEndEvent` and `SnapshotEvent`) and `ErrorResponse` into `components.schemas` via `TypeAdapter(...).json_schema(ref_template="#/components/schemas/{model}")`.
     - Declare `ErrorResponse` on 4xx/5xx `responses=` for every route.
     - `pr_reviewer/openapi.py` uses `app.openapi()`, so the dump and the live `/openapi.json` are identical.
     - Add `guidelines_router` to `api/routes/__init__.py` `__all__`.
  6. **Dashboard list.** `GET /api/reviews?status=&limit=` returns a slim `ReviewListItem` (no findings), ordered by `created_at DESC`. _[optional]_ `source_type` filter and `cursor`/`next_cursor` pagination.
  7. `pnpm api-types` regenerates `openapi.json` and `schema.d.ts`. Commit both.
- **Tests:**
  - `test_api_reviews.py`:
    - `/files` shape and redaction;
    - `PATCH` finding status: 400 outside `awaiting_approval`, 404 for a finding belonging to another review;
    - a dismissed finding is excluded from `post_or_export` (for both the export and the mocked GitHub post);
    - rejected → `status = "rejected"` with `action_results`;
    - the `modify` summary is persisted;
    - the list `status` filter.
  - `test_stream.py`:
    - `node_start`/`node_end` pair for every graph node;
    - no `__interrupt__` node events;
    - ids are monotonic within a boot;
    - `Last-Event-ID` (same boot) replays only newer events;
    - a different-boot id replays all;
    - an empty history yields a `snapshot`;
    - an unknown review → JSON 404;
    - the stream closes after `completed`;
    - no frame contains diff text.
  - `test_service.py`: startup marks orphaned `analyzing` reviews `failed`/`interrupted_by_restart` and leaves `awaiting_approval` untouched.
  - `test_openapi.py`:
    - `components.schemas` contains `ReviewStreamEvent`, `NodeEndEvent`, `SnapshotEvent`, and `ErrorResponse`;
    - `app.openapi()` equals the committed `openapi.json` (drift guard).
- **Validation:**
  - `pnpm test:api`, `pnpm lint:api`, and `pnpm typecheck:api` are green.
  - `pnpm api-types` produces no diff.
  - `test_docs.py` passes with the new routes/events documented.

### Phase 8: React 19 Web UI & OpenAPI Client Types

- **Goal:** Accessible, modern web interface with a diff viewer, inline findings, severity filters, live progress, and an approval workflow, consuming only the Phase 7.5a/7.5b contract. **No backend changes in this phase.** Any newly discovered backend need goes back to a Phase 7.5b follow-up.
- **Entry criteria:** Phases 7.5a and 7.5b are merged and `pnpm api-types` is clean.
- **Serving model:**
  - The SPA is served by Vite in dev (`pnpm dev:web`) and by `vite preview` for a production-like run. Both proxy `/api` to `127.0.0.1:${API_PORT}`; FastAPI does **not** serve `dist/`.
  - `vite.config.ts` defines identical `server.proxy` and `preview.proxy` entries for `/api`. A `configure(proxy)` hook registers `proxy.on("proxyReq", …)`, which sets `X-Reviewer-Session` from `process.env.REVIEWER_SESSION_TOKEN` when set, otherwise by reading `apps/api/data/.session-token` **on every request** (the file may appear or change after Vite starts). It does not set `changeOrigin` and leaves `Origin`/`Sec-Fetch-*` untouched. If the file is missing, the request is forwarded without the header and the API returns 403, which the UI shows as "API not ready".
  - `server.allowedHosts` and `preview.allowedHosts` are set explicitly to `["localhost", "127.0.0.1"]`.
  - **CSP is a response header, not a `<meta>` tag**, because browsers ignore `frame-ancestors` in `<meta>`. It is set via `preview.headers`: `default-src 'self'; img-src 'self' data:; connect-src 'self'; style-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'`. Dev (`server.headers`) sets no CSP, because `@vitejs/plugin-react`'s inline refresh preamble and Vite's injected styles require inline script/style. The Playwright E2E runs against `vite preview` and asserts the header is present.
- **Dependencies to add (`apps/web` devDependencies):** `msw`, `axe-core` (called directly through a small `test/axe.ts` helper; `vitest-axe` is unmaintained), `@playwright/test`, `@axe-core/playwright`. _[optional]_ `@vitest/coverage-v8`. No new runtime dependencies. The typed client is hand-written over api-types `paths` (study-tutor pattern), so no `openapi-fetch` is added.
- **Route map (`app/routes.tsx`):**

  | Path           | Page                  | Purpose                                                                              |
  | -------------- | --------------------- | ------------------------------------------------------------------------------------ |
  | `/`            | `ReviewDashboardPage` | Review history (status filter; _[optional]_ source filter, cursor) + `NewReviewForm` |
  | `/reviews/:id` | `ReviewPage`          | Live node progress, summary, findings with severity filter, diff viewer, approval    |
  | `/guidelines`  | `GuidelinesPage`      | Create, list, delete guidelines                                                      |
  | `*`            | `NotFoundPage`        | 404                                                                                  |

- **Files (mirroring `study-tutor/apps/web/src`, see §3):**
  - `api/http.ts`:
    - `apiFetch` and `ApiError`.
    - `toApiError` parses `{detail, code, errors?}`.
    - Network failures map to `code: "network_error"`.
  - `api/client.ts` has typed functions for every Phase 7.5a/7.5b route.
  - `api/types.ts` re-exports component types, including `ReviewStreamEvent`.
  - `api/sse.ts` is a `fetch` + `ReadableStream` reader. It:
    - handles CRLF and chunk-split frames;
    - parses `id:`, `event:`, `data:` and ignores `:` comments;
    - reconnects with exponential backoff (1 s → 30 s, max 6 attempts) sending `Last-Event-ID`;
    - de-duplicates by id;
    - stops on terminal events;
    - cancels via `AbortController`. Effect cleanup aborts, so the stream is not opened twice under StrictMode.
  - `app/`: `routes.tsx`, `Layout.tsx` (nav, skip link, `<main id="main">`), `NotFoundPage.tsx`, `queryClient.ts` (no retry on 4xx, mutations never retry), `queryKeys.ts`.
  - **`components/Markdown.tsx` is the only render path for LLM- or diff-derived text.** It:
    - wraps `react-markdown` with `skipHtml`, and must never use `rehype-raw`;
    - uses a `urlTransform` that allows only `http:`, `https:`, `mailto:` and drops everything else;
    - overrides `img` to render nothing (blocks tracking beacons);
    - renders links with `rel="noopener noreferrer" target="_blank"`;
    - renders `[REDACTED_SECRET]` as a visible "redacted" `Badge`.
  - `components/ui/`: Alert, Badge, Button, Card, `ConfirmDialog` (native `<dialog>`, focus moves in on open and returns to the trigger on close, Esc closes unless pending), TextArea, TextField.
  - `lib/`: `focus.ts`, `format.ts`, `labels.ts` (severity/category/status labels).
  - `features/dashboard/`: `ReviewDashboardPage.tsx`, `ReviewList.tsx`, and `NewReviewForm.tsx` with two tabs:
    - **Paste/upload diff:** textarea + `.diff`/`.patch` file input read client-side, with a size check against `max_diff_size_kb` from `GET /api/meta`.
    - **GitHub PR:** URL or owner/repo/number. Disabled with an explanation when `GET /api/meta` reports `token_configured: false`.
    - **There is no filesystem-path or git-range input in the UI.**
  - `features/review/`:
    - `ReviewPage.tsx` loads the review, `/files`, and the stream.
    - `useReviewStream.ts` folds SSE events into per-node state. On `awaiting_approval`, `completed`, or `snapshot` it invalidates the review query instead of trusting streamed payloads.
    - `NodeProgress.tsx` shows a per-node pending/running/done list driven by `node_start`/`node_end`, with a polite `role="status"` live region announcing transitions.
    - `DiffViewer.tsx`:
      - per-file collapsible sections;
      - a `<table>` with old/new line-number `<th scope="row">` cells;
      - files over 500 lines render the first 500 rows plus a "Show remaining N lines" button (no virtualization library in v1);
      - inline `FindingCard` anchors at `file_path` + `line_start`;
      - all diff text rendered as text nodes, never `dangerouslySetInnerHTML`, with no syntax highlighter in v1.
    - `FindingCard.tsx` has severity/category badges, a corroboration badge, Markdown description/suggestion, and Accept/Dismiss buttons (PATCH; disabled outside `awaiting_approval`).
    - `SeverityFilter.tsx` is a toggle group (`aria-pressed`, keyboard reachable).
    - `ApprovalModal.tsx` is built on `ConfirmDialog` and mirrors `ReviewAdvanceCommand` exactly:
      - Action is approve, reject, or modify. Modify opens an editable summary validated as `ReviewSummary`.
      - Optional feedback.
      - `export_markdown` checkbox, default on.
      - **`post_github` checkbox, default off**, shown only for `source_type == "github_pr"` with the token configured. It displays the stored target `owner/repo#number @ head_sha[:7]` and the count of non-dismissed findings that will be posted.
      - No optimistic updates: there is a pending state, 409 `review_conflict` and 400 `invalid_state` render as `Alert`s, and the review query is invalidated on success.
      - After completion the page shows `action_results` per action (completed/skipped/failed + code).
  - `features/guidelines/GuidelinesPage.tsx`:
    - Create from a textarea or a `.md`/`.txt` upload, with a client-side check against `guideline_max_chars` from `GET /api/meta`.
    - Content renders through `Markdown`.
    - Delete goes through `ConfirmDialog`.
  - `test/`: `server.ts`, `handlers.ts`, `fixtures.ts` (typed from api-types), `render.tsx` (`renderApp` with `MemoryRouter` + fresh `QueryClient`), `sse.ts` (`sseResponse` helper). `test-setup.ts` handles the MSW lifecycle with `onUnhandledRequest: "error"`, adds the `HTMLDialogElement.showModal` polyfill, and registers MSW. `test/axe.ts` exports `expectNoAxeViolations(container)` over `axe-core` (with the `color-contrast` rule disabled in jsdom).
  - `.oxlintrc.json` is copied from study-tutor. Add a `lint:web` guard (`grep -rnE "localStorage|sessionStorage|Authorization|dangerouslySetInnerHTML|rehype-raw" apps/web/src` must be empty) to the `lint` script.
  - `e2e/approve-flow.spec.ts` (Playwright). `playwright.config.ts` `webServer` starts the API (`uvicorn pr_reviewer.main:create_app --factory`) with `REVIEWER_USE_FAKE_MODEL=1`, `REVIEWER_SESSION_TOKEN=e2e-token`, and temp `REVIEWER_DATABASE_PATH`/`REVIEWER_CHECKPOINT_PATH`/`REVIEWER_CHROMA_PATH`, then `vite build && vite preview` with the **same** `REVIEWER_SESSION_TOKEN=e2e-token` in its env, so the proxy uses it (no token file is written when the env var is set). The spec drives the UI only (keyboard-only for the approve step): create a review from `sample_security.diff`, watch progress, dismiss one finding, approve with `export_markdown`, and see `completed` with action results. It also runs `@axe-core/playwright` (WCAG 2.2 AA, including color contrast) on all four routes. Root script: `test:e2e`, kept out of `pnpm test` so the default suite stays browser-free.
- **Validation (each item is a named test):**
  - `api/sse.test.ts`:
    - CRLF and chunk-split frames.
    - Comment frames are ignored.
    - Abort cancels the reader.
    - Reconnect sends `Last-Event-ID`, and duplicate ids are dropped.
    - No reconnect after a terminal event.
  - `api/http.test.ts`: the `{detail, code, errors}` envelope maps to `ApiError`; a network failure gives `network_error`.
  - `app/queryClient.test.tsx`: no retry on 4xx.
  - `components/Markdown.test.tsx` XSS corpus:
    - `<script>` renders inert.
    - A `[x](javascript:alert(1))` link gets no `href`.
    - `![](https://evil/?q=…)` produces no `<img>`.
    - `<img onerror>` stays text.
    - A malicious filename in `DiffViewer` stays text.
    - A redacted secret renders as the "redacted" badge.
  - `features/review/useReviewStream.test.tsx`: the MSW stream drives per-node states, the live region announces, and disconnect + reconnect yields no duplicate findings.
  - `features/review/ApprovalModal.test.tsx`:
    - Focus moves into the dialog.
    - Esc closes, but is blocked while pending, and focus returns to the trigger.
    - `post_github` is unchecked by default and hidden for `local_diff`.
    - The POST body is asserted exactly.
    - 409 renders an Alert.
  - `features/review/DiffViewer.test.tsx`: findings anchor to the correct row, collapse is keyboard-operable, and a 5 000-line fixture renders ≤ 500 rows until "Show remaining" is activated.
  - `features/dashboard/NewReviewForm.test.tsx`: an oversized diff is blocked client-side using the `/api/meta` limit, the GitHub tab is disabled when the token is not configured, and there is no path input.
  - Every page test calls `await expectNoAxeViolations(container)`. Color contrast is checked by the Playwright axe run, because jsdom cannot compute styles.
  - All interactive targets are ≥ 24×24 px (WCAG 2.5.8). Visible focus indicators use `focus-visible:` rings. Placeholder text contrast is ≥ 4.5:1 (the scaffold's `placeholder:text-slate-500` on slate-900 is ~3.7:1 and must change).
  - _[optional]_ Coverage thresholds in `vitest.config`: lines ≥ 80 %, branches ≥ 75 %.
  - `pnpm test:web`, `pnpm lint:web` (including the grep guard), `pnpm typecheck:web`, `pnpm build`, and `pnpm test:e2e` are green.

### Phase 9: End-to-End Verification, Documentation & Evaluation Note

- **Goal:** Complete the documentation, produce a reproducible real-model evaluation, and prove a clean clone works from documented commands.
- **Entry criteria:** Phases 7, 7.5a, 7.5b and 8 merged to `main`.
- **Deliverables:**
  1. **Demo fixes:**
     - `pnpm demo:fake` reviews `sample_security.diff`, so it shows non-zero findings, including the `[REDACTED_SECRET]` critical finding.
     - Fix the literal `[bold]…[/bold]` markup in the summary panel.
     - `pnpm demo` prints an explicit "FALLBACK: Ollama unreachable, using FakeReviewerModel" banner.
     - New `--require-ollama` flag (root script `demo:real`) exits non-zero when Ollama or the model is unavailable.
  2. **Ground truth, `apps/api/eval/labels.yaml`:**
     - For each sample diff, list the expected findings: `{file, line_start, line_end, category, min_severity}`.
     - `sample_feature.diff` is the **negative control** (expected: none).
     - `sample_binary.diff` expects an empty report.
     - Add at least 3 new synthetic labeled diffs to `apps/api/sample_data/`: `sample_off_by_one.diff` (correctness), `sample_resource_leak.diff` (correctness), and `sample_maintainability.diff` (complexity/naming).
     - All eval inputs are synthetic or public. **No proprietary repository code.**
  3. **Evaluation harness, `apps/api/scripts/evaluate.py`** (root script `pnpm eval`, which requires Ollama and is not part of `pnpm test`):
     - Runs each labeled diff N = 3 times against `qwen2.5-coder:7b`, each in a fresh temp `data/` dir.
     - Captures the `pr_reviewer.metrics` JSON lines wired in Phase 7.5a.
     - Matches findings to labels on `file` + `category` + `|line − label| ≤ 2`.
     - Reports per diff and in aggregate:
       - latency median/max;
       - LLM calls, retries, failures;
       - precision, recall, false positives per diff (including the negative control);
       - line-hallucination rate: findings pruned or clamped by `LocationValidator` divided by raw specialist findings. Post-validation location accuracy is 100 % by construction, so it is not reported as a result. This requires `validate_locations` to record pruned/clamped counts in the metrics line, which Phase 9 adds;
       - structured-output validity rate.
     - Writes `docs/eval-results.json` with aggregates and identifiers only: no diff text, snippets, or finding bodies.
  4. **`docs/evaluation.md`** follows the `study-tutor/docs/evaluation.md` layout:
     - **Setup:** model + digest (`ollama show`), Ollama version, CPU/GPU/RAM, OS, date, N.
     - **Results table** generated from `eval-results.json`.
     - **What worked.**
     - **What failed.**
     - **What I would improve.**
     - **Limitations / sample-size caveat.**
     - If Ollama is unavailable at write time, the section says **"Real-model run: skipped"** with the reason, and the fake-model numbers are clearly labeled as such. They are never presented as real.
  5. **`README.md`:**
     - Prerequisites, quick start, pnpm commands table (including `demo:real`, `eval`, `test:e2e`, `verify:clean`), and configuration table.
     - **Web UI section:** route table, serving model, session-token note. _[optional]_ screenshots `docs/screenshots/*.png` captured from the Playwright run.
     - **Sample input/output:** a diff excerpt from `sample_security.diff` plus a rendered report excerpt with at least one finding (severity, file:line, rationale).
     - Links to `docs/graph.svg`, `docs/architecture.md`, and `docs/evaluation.md`.
  6. **`docs/architecture.md`:**
     - Updated node table (redaction-in-ingest, `post_or_export` rules).
     - SSE sequence diagram including `node_end`, ids, and reconnect.
     - Browser-boundary/threat-model section mirroring §6.
     - Web route table.
  7. **`.env.example` (`apps/api/.env.example`)** lists every `Settings` field. Add a root `.env.example` that points to it.
  8. **Clean-clone gate, `scripts/verify-clean.sh`** (root script `verify:clean`):
     - `git clone --depth 1 file://$PWD` of `HEAD` into a temp dir, then `pnpm run setup && pnpm lint && pnpm typecheck && pnpm test && pnpm demo:fake && pnpm build`.
     - Exits non-zero on the first failure. Runs against the **committed** tree.
  9. **CI, `.github/workflows/ci.yml`:**
     - On push/PR: uv + pnpm cache and the same steps as `verify-clean.sh` using the fake model. Ollama-dependent steps are excluded.
     - _[optional]_ A `pnpm test:e2e` job with Playwright browsers.
     - _[optional]_ A `gitleaks` scan. The `test_docs.py` secret-pattern assertion is the mandatory guard.
  10. **Live-model smoke test:** an opt-in `@pytest.mark.ollama` test, skipped unless `REVIEWER_RUN_OLLAMA_TESTS=1`, that checks structured-output validity for one diff against the real model.
  11. **Stale document handling:** prepend a banner to `docs/review-report.md` stating it audits plan v1.1 and is superseded by the v1.2 revision log (§9).
- **New doc-contract assertions in `test_docs.py`:**
  - Every `Settings` field appears in `apps/api/.env.example`.
  - `evaluation.md` contains the headings "Setup", "What worked", "What failed", and "What I would improve".
  - README contains a "Sample input/output" section and links `docs/graph.svg` and `docs/evaluation.md`.
  - Every web route in `apps/web/src/app/routes.tsx` appears in README and `architecture.md`.
  - Every `ReviewStreamEvent` member, including `node_end`, appears in `architecture.md`.
  - `docs/` and `README.md` contain no `[REDACTED_SECRET]`-adjacent secrets or `ghp_`/`glpat-`/`AKIA` patterns.
- **Validation:**
  - `pnpm verify:clean` passes on the tagged commit.
  - CI is green.
  - `test_docs.py` passes.
  - `docs/evaluation.md` is generated from a recorded `pnpm eval` run (or explicitly marked skipped).
  - Tag `v1.0.0`.
  - Optional: LICENSE and CHANGELOG (study-tutor has neither, so these are not gating).

---

## 8. Definition of Done & Acceptance Criteria

1. **Location Accuracy:** Every reported finding references an actual changed file and valid line number within the diff, strictly validated by `LocationValidator`.
2. **Graceful Degenerate Case Handling:** Empty diffs, binary-only diffs, and malformed patches are handled gracefully with clear diagnostic messages.
3. **Strict Zero-Posting Without Approval:** No comments, reviews, or external mutations are executed without explicit human approval via `ReviewAdvanceCommand`. _(v1.2)_ Posting:
   - happens only for `github_pr` reviews;
   - goes only to the server-stored target;
   - excludes dismissed findings;
   - requires the `post_github` action to be explicitly opted into in the UI (default off).

   Approval requests from a foreign Host/Origin, with cross-site fetch metadata, or without the session token are rejected (verified by `test_security.py`). HTTP never accepts filesystem paths.

4. **Resilience & Resumption:** Process restarts preserve review state; resumed sessions restore findings and pending approvals from SQLite checkpoints.
5. **Privacy Enforcement:** All credentials, private keys, and secrets are redacted prior to LLM processing; zero code or secrets appear in execution logs. _(v1.2)_ Redaction covers context lines.
   - Diffs are redacted before the graph input state is built at every entry point (HTTP, CLI, demo).
   - No unredacted diff text is stored in `checkpoints.db`/`demo_checkpoints.db`, returned by any API route, or emitted over SSE (verified by `test_privacy.py`).
   - LLM output is re-redacted before persistence and posting.
   - The GitHub token never reaches the browser.
   - Upstream error bodies never reach clients.
6. **Mandated Failure-Path Coverage:** All 4 failure paths (_missing input, tool failure, invalid model output, timeout_) and graph termination proofs are covered by automated tests.
7. **Documentation & Verifiability:** `README.md` documents setup, configuration, sample input/output, the web UI, and sample runs; `docs/architecture.md` documents all graph nodes, SSE events, web routes, and the browser threat model; `test_docs.py` asserts documentation accuracy.
8. **(v1.2) Web UI Quality:**
   - All Phase 8 named tests pass.
   - Zero axe violations (WCAG 2.2 AA) on every route in Playwright.
   - The keyboard-only approve flow is covered by the E2E spec.
   - LLM/diff content renders only through the hardened `Markdown` component or as text nodes.
9. **(v1.2) Reproducible Evaluation:** `docs/evaluation.md` is derived from `docs/eval-results.json` produced by `pnpm eval` against labeled ground truth, and includes the PDF's what-worked / what-failed / what-I'd-improve sections.
10. **(v1.2) Clean Install:** `pnpm verify:clean` and the mandatory CI job pass on the committed tree using only documented commands.
11. **(v1.2) Optional items:** anything marked _[optional]_ in §6 or Phases 7.5a–9 may be deferred without blocking Done, but each deferral must be listed under "What I would improve" in `docs/evaluation.md`.

---

## 9. Revision Log

### v1.2 (2026-11-20): Pre-implementation review of Phases 8 & 9

A four-reviewer audit (API contract, frontend parity/a11y, spec/evaluation, security) found that the v1.1 Phase 8/9 plans assumed backend capabilities that did not exist and contained untestable validation criteria. Changes:

| #   | Finding (v1.1)                                                                                                                      | Resolution (v1.2)                                                                 |
| --- | ----------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------- |
| 1   | No endpoint serves diff hunks; DiffViewer had no data source                                                                        | `review_files.hunks_json` + `GET /api/reviews/{id}/files` (Phase 7.5b #1)         |
| 2   | SSE events absent from OpenAPI; no `node_end`, ids, heartbeat, reconnect; 30 s idle close; unknown-review stream crashes after 200  | Phase 7.5b #4–5                                                                   |
| 3   | Finding accept/dismiss had a repository method but no route; dismissed findings still posted                                        | `PATCH …/findings/{id}`; `post_or_export` excludes dismissed (Phase 7.5b #2)      |
| 4   | `post_or_export` posted to any `repo_path_or_url` regardless of `source_type`; owner/repo unvalidated in API path                   | Server-stored GitHub target, `github_pr` only, owner/repo regex (Phase 7.5a #2–3) |
| 5   | No auth / Host check; CORS `allow_credentials=True` + wildcards; DNS rebinding could trigger approval & posting                     | §6 Local API Threat Model; Phase 7.5a #1                                          |
| 6   | Redactor skipped context lines; raw diff stored in checkpoints; LLM output not re-redacted                                          | §6 redaction rules; §4 `ingest_diff`; Phase 7.5a #5                               |
| 7   | Metrics helpers never called in production code; evaluation had no data source                                                      | §6 Wiring; Phase 7.5a #9                                                          |
| 8   | Approval outcome never persisted; rejected reviews ended `completed`; `approved_actions` free-form and unknown actions "completed"  | §5 columns, `rejected` status, `ExternalAction` enum (Phase 7.5a #4, 7.5b #3)     |
| 9   | Error envelope mis-declared in OpenAPI; 422 leaked server file paths; upstream bodies echoed in `detail`                            | `ErrorResponse` component, sanitized handlers (§6 item 8, 7.5a #6, 7.5b #5)       |
| 10  | Unbounded SSE history/subscribers/locks, guideline size, request body, concurrent analyses                                          | §6 items 6–7; Phase 7.5a #7–8                                                     |
| 11  | Phase 8 omitted study-tutor's app shell, http/error layer, query client, Markdown, ConfirmDialog, test harness; `msw` not installed | §3 web layout; Phase 8 files & dependencies                                       |
| 12  | No route map or "start a review" flow; scaffold implied filesystem-path input                                                       | Phase 8 route map, `NewReviewForm` (diff text / GitHub URL only)                  |
| 13  | ApprovalModal unspecified vs. `ReviewAdvanceCommand`; no explicit opt-in for posting                                                | Phase 8 ApprovalModal spec (`post_github` default off, target shown)              |
| 14  | Untestable validation ("full keyboard accessibility", "SSE reflects progress")                                                      | Named Vitest specs, axe-core, Playwright + axe contrast                           |
| 15  | Markdown/XSS and tracking-image exfiltration risk from LLM text                                                                     | Hardened `Markdown` component, CSP, XSS test corpus, lint grep guard              |
| 16  | Evaluation lacked ground truth, method, and PDF-required sections                                                                   | `eval/labels.yaml`, `scripts/evaluate.py`, `pnpm eval`, evaluation.md layout      |
| 17  | Clean install verified manually only (committed tree fails `ruff format --check`)                                                   | `scripts/verify-clean.sh`, CI workflow, Phase 7.5a entry criterion                |
| 18  | `pnpm demo` silently falls back to fake model; `demo:fake` shows 0 findings and literal `[bold]` markup                             | Fallback banner, `--require-ollama`/`demo:real`, demo uses `sample_security.diff` |
| 19  | README lacked sample I/O; `test_docs.py` didn't cover `.env.example`, evaluation headings, web routes, secrets in docs              | Phase 9 README deliverables + new `test_docs.py` assertions                       |
| 20  | Existing DBs would not pick up schema changes (`CREATE TABLE IF NOT EXISTS`)                                                        | `PRAGMA user_version` gate with `db:reset` instruction (§5)                       |

### v1.2 follow-up (2026-11-20): Independent re-review of the v1.2 draft

The re-review verdict on the first v1.2 draft was NOT READY: two claims were false against the code, and three Phase 8 needs had no backend mechanism. Changes:

| #   | Finding (v1.2 draft)                                                                                                          | Resolution                                                                                                                             |
| --- | ----------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------- |
| R1  | `TrustedHostMiddleware` + session token would break existing tests (`base_url="http://test"`, `testserver`, no token)         | `allowed_hosts`/`session_token` Settings; conftest + shared `api_client` fixture migration (7.5a #1)                                   |
| R2  | Raw diff reaches `checkpoints.db` via the step −1 input checkpoint (`service.py` input state; CLI; demo)                      | Redact at every entry point before building input state; `test_privacy` scans all checkpoint rows (7.5a #5)                            |
| R3  | `post_or_export` cannot see dismissed status (`deduplicated_findings` has no id); `update_finding_status` not review-scoped   | `excluded_fingerprints` via resume payload; `WHERE id=? AND review_id=?` + 404 (7.5b #2)                                               |
| R4  | HTTP `ReviewCreate` still accepts `repo_path_or_url`/`source_type` (static analysis runs in that dir); `pr_url` regex `[^/]+` | HTTP accepts `local_diff` only, no path field; owner/repo regex applied to `pr_url` too (7.5a #2–3)                                    |
| R5  | No mechanism for `node_start`-before-run / `node_end`                                                                         | `astream(stream_mode=["updates","tasks"])`; skip `__interrupt__`; never forward task payloads (7.5b #4)                                |
| R6  | Session token goes stale under `uvicorn --reload`; proxy read at config load; preview origins missing from CORS               | Lifespan-resolved, reused token file; per-request proxy read; `:4173` origins (§6 item 3, 7.5a #1)                                     |
| R7  | CSP `<meta>` ignores `frame-ancestors` and breaks Vite dev preamble                                                           | CSP via `preview.headers` only; none in dev (Phase 8 serving model)                                                                    |
| R8  | In-memory SSE history and ids reset on restart; orphaned `analyzing` reviews ping forever                                     | `{boot_id}:{seq}` ids, `snapshot` event, startup orphan → `failed` (7.5b #4)                                                           |
| R9  | Metrics: `advance_review` unwrapped; swallowed exceptions record no failure                                                   | Wrap `advance_review`; explicit `record_outcome("failed")` (§6 Wiring)                                                                 |
| R10 | Schema gate assumed old DBs report version 1 (they report 0)                                                                  | Table-presence check at `user_version == 0`, checked before DDL (§5)                                                                   |
| R11 | Proxied GETs without `Origin` (e.g. `/stream`) bypass the Origin check                                                        | `Sec-Fetch-Site` cross-site/same-site rejection on all `/api` routes (§6 item 2)                                                       |
| R12 | E2E seeded via `demo:fake`, which never starts the API or writes `reviewer.db`                                                | Playwright `webServer` boots the API with `REVIEWER_USE_FAKE_MODEL=1` and temp paths (Phase 8)                                         |
| R13 | `ingest_diff` puts `str(exc)` in `state.error`, which flows into the persisted summary                                        | Added to §6 item 8 and 7.5a #6                                                                                                         |
| R14 | UI needed the size limits but no endpoint exposed them                                                                        | `GET /api/meta` replaces `/api/github/status` (7.5a #1)                                                                                |
| R15 | Consistency: §2 CLI "HTTP"; §3 `openapi.py` location and missing files; §4 missing `modified_summary`; hard-coded test count  | Fixed in §2–§4 and 7.5a entry criteria; `app.openapi` override specified (7.5b #5)                                                     |
| R16 | Phase 7.5 too large; several items gold-plated for a single-user local project                                                | Split into 7.5a/7.5b; `[optional]` markers (concurrency caps, cursor, coverage, gitleaks, CI E2E, screenshots, virtualization dropped) |
| R17 | "Location accuracy 100 %" measures nothing; `vitest-axe` unmaintained                                                         | Report line-hallucination rate instead; `axe-core` helper instead of `vitest-axe`                                                      |

### v1.2 final verification (2026-11-20)

The final verification verdict was READY WITH MINOR FIXES. All seven items are applied:

- Paused or errored `tasks` results emit no `node_end`.
- E2E and proxy token sourcing comes from `REVIEWER_SESSION_TOKEN`, and a `session_token_path` setting was added.
- `redact_diff_text` preserves line count; `redact_diff_lines` was flawed and is reimplemented.
- A shared `_create_review` path is used, with `ingest_diff` reading from `github_target`.
- The optional dashboard features are marked as optional in the route table.
- The `test/axe.ts` location is fixed.
- The `compute_fingerprint` source and timing are specified, and `ReviewStatus` is widened.
