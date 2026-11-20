# AI Pull Request Reviewer — Architecture Specification

This document details the architectural design, workflow DAG, data models, privacy controls, and human-in-the-loop gating mechanisms of the **AI Pull Request Reviewer**.

---

## 1. System Topology & Monorepo Structure

```mermaid
flowchart TD
  subgraph Client Layer
    Browser["React 19 SPA<br/>(Vite, Tailwind v4, TanStack Query)"]
    CLI["CLI Application<br/>(pr-reviewer Typer/Rich)"]
  end

  subgraph Service Layer ["FastAPI Application (apps/api)"]
    API["FastAPI Routers<br/>(reviews, health, github, guidelines)"]
    Service["ReviewerService<br/>(per-review asyncio.Lock)"]
  end

  subgraph Workflow Engine ["LangGraph Review Engine"]
    DAG["StateGraph DAG<br/>(Bounded acyclic execution)"]
    Checkpointer["AsyncSqliteSaver<br/>(data/checkpoints.db)"]
  end

  subgraph Specialist Analysis ["Parallel Specialist Branching"]
    CorrectnessNode["Correctness Specialist<br/>(Logic, edge cases, nulls)"]
    SecurityNode["Security Specialist<br/>(Vulnerabilities, [REDACTED_SECRET])"]
    MaintainabilityNode["Maintainability Specialist<br/>(Complexity, typing, style)"]
  end

  subgraph Quality Validation Layer
    Validator["LocationValidator<br/>(Prunes line hallucinations)"]
    Dedup["Deduplication & Ranking<br/>(Fingerprint merging & severity sorting)"]
    Synthesizer["Report Synthesizer<br/>(Executive summary & recommendations)"]
  end

  subgraph Safety Barrier
    Gate["Human Approval Gate<br/>(interrupt barrier)"]
    Actions["External Post / Export<br/>(Gated execution)"]
  end

  subgraph Persistence Layer
    DB[("Reviewer Relational DB<br/>data/reviewer.db")]
    Chroma[("ChromaDB Vector Store<br/>data/chroma")]
  end

  CLI --> DAG
  Browser --> API --> Service --> DAG
  DAG --> Checkpointer
  DAG --> CorrectnessNode & SecurityNode & MaintainabilityNode
  CorrectnessNode & SecurityNode & MaintainabilityNode --> Validator
  Validator --> Dedup --> Synthesizer --> Gate
  Gate --> Actions
  Actions --> DB
```

---

## 2. LangGraph Execution DAG & Termination Guarantees

The core review engine is implemented as a Directed Acyclic Graph (DAG) using LangGraph's `StateGraph`.

### 2.1 Graph Nodes & Routing

```mermaid
flowchart TD
  START((start)) --> ingest_diff
  ingest_diff --> parse_and_redact

  parse_and_redact -- "empty / binary" --> empty_diff_report
  parse_and_redact -- "has code changes" --> retrieve_guidelines

  retrieve_guidelines --> fan_out{"parallel fan-out"}
  fan_out --> review_correctness
  fan_out --> review_security
  fan_out --> review_maintainability

  review_correctness --> fan_in{"fan-in barrier"}
  review_security --> fan_in
  review_maintainability --> fan_in

  fan_in --> validate_locations
  validate_locations --> deduplicate_and_rank
  deduplicate_and_rank --> static_analysis_compare
  static_analysis_compare --> synthesize_report
  synthesize_report --> human_approval_gate

  human_approval_gate -- "interrupt(wait for approval)" --> post_or_export
  post_or_export --> finish
  empty_diff_report --> finish
  finish --> END((end))
```

### 2.2 Node Transition Table

| Step | Node Name                 | Execution Type     | Description                                                                               |
| :--- | :------------------------ | :----------------- | :---------------------------------------------------------------------------------------- |
| 1    | `ingest_diff`             | Sequential         | Parses raw diff input into serialized `FileDiff` structures.                              |
| 2    | `parse_and_redact`        | Conditional Router | Checks for empty or binary diffs; routes to `empty_diff_report` or `retrieve_guidelines`. |
| 2a   | `empty_diff_report`       | Fast-Path Terminal | Generates clean 100/100 summary for binary/empty diffs and routes to `finish`.            |
| 3    | `retrieve_guidelines`     | Fan-Out Origin     | Loads team standards from ChromaDB and branches to specialists.                           |
| 4    | `review_correctness`      | Parallel Branch    | Evaluates edge cases, null safety, and logic errors.                                      |
| 5    | `review_security`         | Parallel Branch    | Identifies OWASP vulnerabilities and hardcoded `[REDACTED_SECRET]` tokens.                |
| 6    | `review_maintainability`  | Parallel Branch    | Analyzes naming, cyclomatic complexity, docstrings, and typing.                           |
| 7    | `validate_locations`      | Fan-In Barrier     | Re-synchronizes parallel branches and runs `LocationValidator`.                           |
| 8    | `deduplicate_and_rank`    | Sequential         | Fuzzy proximity deduplication and strict severity sorting.                                |
| 9    | `static_analysis_compare` | Sequential         | Cross-corroborates linter alerts (Ruff/Bandit).                                           |
| 10   | `synthesize_report`       | Sequential         | Generates executive narrative, score, and recommendations.                                |
| 11   | `human_approval_gate`     | Interrupt Barrier  | Calls `interrupt()`, commits state to SQLite, and halts until approved.                   |
| 12   | `post_or_export`          | Gated Action       | Executes approved side-effects (`export_markdown`, `post_github`).                        |
| 13   | `finish`                  | Terminal           | Records durable domain records in `reviewer.db`.                                          |

### 2.3 Graph Termination Proof

- **Zero Cycle Invariant:** The graph topology has strictly monotonic edge transitions and contains zero backward or loop edges.
- **Bounded Step Limit:** Any diff follows one of two deterministic paths:
  - _Empty/Binary path:_ Exactly 4 step transitions.
  - _Parallel review path:_ Exactly 11 step transitions.
- **Recursion Backstop:** Compiled with `recursion_limit=50`. Verified by automated test `test_graph_termination_bounded_steps`.

---

## 3. Programmatic Location Validation (`LocationValidator`)

To eliminate hallucinated line numbers in LLM review findings, the parser and validation engine work algorithmically:

1. **Interval Tracking in Parser:**
   During unified diff parsing in `UnifiedDiffParser`, each added or modified line is recorded into a set of line intervals:
   ```python
   # FileDiff.modified_intervals: set[tuple[int, int]]
   # e.g., {(14, 25), (42, 45)}
   ```
2. **Line Citation Verification:**
   Before findings are persisted or displayed, `LocationValidator.validate_findings()` verifies that `[line_start, line_end]` intersects with `modified_intervals`.
3. **Clamping & Reclassification:**
   - Findings partially overlapping changed lines are clamped to the exact modified interval.
   - Findings referencing unchanged context lines are reclassified to file-level notes (`line_start=0, line_end=0`) or filtered out.

---

## 4. Privacy, Security & Secret Redaction

### 4.1 Zero-Leakage Credential Scrubbing

Before any diff content is passed to LLMs or stored:

1. `redactor.py` executes high-entropy regex scans covering:
   - AWS access keys (`AKIA...`) and secret keys
   - GitHub/GitLab personal access tokens (`ghp_...`, `glpat_...`)
   - RSA/OpenSSH private key blocks
   - Bearer tokens, JWT headers, and database connection strings
2. Matched tokens are replaced with `[REDACTED_SECRET]` while preserving code structure and line intervals.

### 4.2 Security Specialist Calibration

The security prompt (`SECURITY_PROMPT` in `llm/prompts.py`) is explicitly calibrated:

> _"Any code line containing `[REDACTED_SECRET]` indicates a confirmed hardcoded credential scrubbed prior to transmission. You MUST generate a finding with category 'security', severity 'critical', titled 'Hardcoded Secret Detected', and recommend extracting credentials into environment variables or secrets managers."_

### 4.3 Structured Metric Privacy

Metrics emitted to `pr_reviewer.metrics` contain only aggregate counters (latency, file count, additions, deletions, finding counts). **No repository source code, diff hunks, prompt text, or credentials are ever logged.**

---

## 5. Persistence Architecture: Dual SQLite Model

Following `study-tutor`'s architecture, operational checkpointing and relational queries are isolated:

```
apps/api/data/
├── checkpoints.db   # LangGraph AsyncSqliteSaver state snapshots
└── reviewer.db      # Relational domain tables (reviews, review_files, findings)
```

1. **Checkpoint Storage (`checkpoints.db`):**
   - Managed by `AsyncSqliteSaver`.
   - Stores serialized snapshots of `ReviewerState` at each graph step.
   - Enables crash recovery and human gate resumption via session `thread_id`.
2. **Relational Database (`reviewer.db`):**
   - Managed via `aiosqlite`.
   - Strictly enforces referential integrity on every connection: `PRAGMA foreign_keys = ON;`.
   - Indexes: `idx_reviews_repo_id`, `idx_review_files_review_id`, `idx_findings_review_id`, `idx_findings_file_id`.

---

## 6. Human Gate Gating & CLI Interaction

1. **Non-Interactive Review (Default):**
   - Runs graph until `human_approval_gate`.
   - Halts execution, writes checkpoint to SQLite, and prints Thread ID:
     ```bash
     Review execution paused at Human Approval Gate.
     To resume and approve external actions, run:
       pr-reviewer resume 93997e83 --action approve
     ```
2. **Resumption Command:**
   - Invokes `pr-reviewer resume <thread_id> --action approve`.
   - Reconstructs graph from checkpoint, delivers `ReviewAdvanceCommand`, and executes approved side effects.
3. **Interactive Mode (`--interactive`):**
   - Renders findings table and summary panel.
   - Prompts for action: `[a]pprove`, `[r]eject`, `[m]odify`.
   - Resumes execution immediately with user's decision.

---

## 7. REST API & Server-Sent Events (SSE) Streaming

The FastAPI backend exposes endpoints for review session lifecycle management, concurrency control, and streaming execution updates:

### 7.1 Endpoint Catalog

| Method | Path                  | Summary               | Description                                                                                                         |
| :----- | :-------------------- | :-------------------- | :------------------------------------------------------------------------------------------------------------------ |
| `GET`  | `/api/health`         | Health & Readiness    | Returns operational status, Ollama reachability, model, and database connection state                               |
| `POST` | `/api/reviews`        | Create Review Session | Ingests raw unified diff payload (`ReviewCreate`), creates relational records, and starts background analysis       |
| `POST` | `/api/github/reviews` | GitHub PR Review      | Ingests GitHub PR metadata & diff read-only (`GitHubReviewCreate`), creates relational records, and starts analysis |
| `GET`  | `/api/reviews`        | List Reviews          | Returns recent review session summaries                                                                             |

| `GET` | `/api/reviews/{id}` | Review Details | Retrieves full `ReviewView` including summary, metrics, and structured findings |
| `POST` | `/api/reviews/{id}/advance` | Human Gate Decision | Delivers `ReviewAdvanceCommand` to resume graph from `human_approval_gate` |
| `GET` | `/api/reviews/{id}/stream` | SSE Progress Stream | Emits Server-Sent Events (`text/event-stream`) with node progress and discovered findings |
| `POST` | `/api/guidelines` | Ingest Guideline | Ingests markdown rule document, stores metadata in SQLite, and indexes embeddings into ChromaDB |
| `GET` | `/api/guidelines` | List Guidelines | Lists all stored coding standards and rule chunk counts |
| `DELETE` | `/api/guidelines/{id}` | Delete Guideline | Removes guideline from both SQLite and ChromaDB vector collection |

### 7.2 Per-Review Concurrency Control & HTTP 409 Conflict

To prevent race conditions and conflicting state updates on active review sessions:

1. `ReviewerService` maintains an in-memory dictionary of per-review locks (`_locks: dict[str, asyncio.Lock]`).
2. When a command or background analysis executes on a `review_id`, the lock is acquired.
3. If an overlapping operation is attempted while the lock is active, the service immediately raises `ReviewConflictError` returning `HTTP 409 Conflict` with envelope:
   ```json
   {
     "detail": "Review session <id> is currently processing another operation",
     "code": "review_conflict"
   }
   ```

### 7.3 Streaming Event Protocol

The SSE stream emits structured JSON payloads conforming to `ReviewStreamEvent`:

- `node_start`: Emitted when any LangGraph node starts processing (`ingest_diff`, `parse_and_redact`, specialists, `validate_locations`, etc.).
- `finding_discovered`: Emitted as findings are validated and deduplicated.
- `awaiting_approval`: Emitted when graph execution reaches `human_approval_gate`.
- `completed`: Emitted when all post-approval export tasks finish.
- `error`: Emitted if an unexpected failure occurs during background execution.

---

## 8. Guideline Vector Storage & Static Analysis Corroboration

### 8.1 Vector Guideline Store (`GuidelineStore` & ChromaDB)

Team coding guidelines and style rules are ingested as Markdown files, parsed into discrete rule passages via `GuidelineParser`, and embedded in ChromaDB (`pr_reviewer_guidelines` collection).

- **Offline Determinism:** Uses `FakeEmbeddingFunction` (term frequency hash embeddings) for tests and zero-dependency offline runs.
- **Production Grounding:** Uses `OllamaEmbeddingFunctionWrapper` with `nomic-embed-text` with configurable timeout (`REVIEWER_EMBEDDING_TIMEOUT_SECONDS`).
- **Graph Retrieval:** At `retrieve_guidelines`, the engine inspects modified file extensions and names to query relevant guidelines, injecting standards into prompt context for specialist LLMs.

### 8.2 Static Analysis & Cross-Correlation (`StaticAnalysisRunner` & `FindingCorrelator`)

- **Capability Discovery:** Checks presence of `ruff` and `bandit` via `shutil.which()`. Missing tools emit warnings and gracefully return empty alert collections without failing the review pipeline (Gap 4).
- **Standalone Diff Staging:** When analyzing standalone diffs without a local git repository, files are staged into a `tempfile.TemporaryDirectory`. Lines preceding changed hunks are padded with empty newlines (`"\n" * (hunk.new_start - 1)`) so that linter line coordinates strictly match unified diff intervals.
- **Exit Code Semantics:** Exit codes `0` and `1` (with valid JSON) are treated as successful linting runs; exit code > 1 or process exceptions are treated as tool failures with graceful fallback.
- **Finding Corroboration:** `FindingCorrelator` links static alerts to LLM `FindingDraft` items by file path, line coordinate interval/proximity (+/- 2 lines), and category relevance. Corroborated findings receive `corroborated_by_tool = "ruff"` or `"bandit"`, confidence rating boosted to `1.0`, and severity promotion when tool severity is higher.

---

## 9. GitHub PR Integration & Strict Zero-Posting Barrier

### 9.1 Async GitHub REST API Client (`GitHubClient`)

`GitHubClient` handles asynchronous, read-only diff ingestion and review publishing via `httpx.AsyncClient`:

- **Read-Only Ingestion:** Fetches pull request metadata (`get_pull_request`) and unified diffs (`get_pull_request_diff` with `Accept: application/vnd.github.v3.diff`).
- **Authentication & Header Isolation:** Propagates optional `Authorization: Bearer <REVIEWER_GITHUB_TOKEN>`. Request/response logging masks tokens (`Bearer ***[REDACTED]***`) in accordance with DoD #5 privacy mandates.
- **Typed Error Mapping:** Maps HTTP 401 to `GitHubAuthError`, HTTP 404 to `GitHubNotFoundError`, and HTTP 403 (with `X-RateLimit-Remaining: 0`) / 429 to `GitHubRateLimitError` (status code 429).
- **Zero-Network Testing:** Accepts `transport: httpx.AsyncBaseTransport | None` to guarantee 100% deterministic offline unit testing via `MockTransport`.

### 9.2 Approved Review Comment Publisher (`GitHubReviewPoster`)

`GitHubReviewPoster` formats and publishes structured review findings to GitHub PRs:

- **Executive Summaries:** Renders risk levels, category breakdown tables, and key recommendations into Markdown.
- **Line-Level Comments:** Formats findings referencing changed hunks into diff comments targeting line coordinates with `suggestion` blocks.
- **Context Filtering:** Findings referencing unchanged context or file-level scopes (`line_start <= 0`) are safely embedded in the executive summary body to prevent GitHub diff validation rejection.

### 9.3 Strict Zero-Posting Barrier (Definition of Done #3)

External mutations to GitHub are strictly prohibited until approved by a human:

1. **Rejection Safeguard:** When resumed with `ReviewAdvanceCommand(action="reject")`, all external actions are skipped (`status="skipped"`). No network requests are made.
2. **Selective Action Filtering:** Comments are published **only** when explicitly approved with `"post_github"` included in `approved_actions`. If only `["export_markdown"]` is approved, GitHub posting is suppressed.
3. **Safe Simulation Mode:** If `REVIEWER_GITHUB_TOKEN` is unset or simulation is requested, `post_or_export` records `status="simulated"` without making external API calls.
4. **Error Containment:** If GitHub returns an error during review posting (e.g. 422 or 429), `post_or_export` captures the `AppError` and records `status="failed"` in `external_action_results`, allowing the graph to finish cleanly without crashing.
