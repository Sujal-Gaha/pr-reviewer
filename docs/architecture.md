# AI Pull Request Reviewer — Architecture Specification

This document details the architectural design, workflow DAG, data models, privacy controls, human-in-the-loop gating mechanisms, SSE streaming protocol, and browser security threat model of the **AI Pull Request Reviewer**.

---

## 1. System Topology & Monorepo Structure

```mermaid
flowchart TD
  subgraph Client Layer
    Browser["React 19 SPA<br/>(Vite, Tailwind v4, TanStack Query)"]
    CLI["CLI Application<br/>(pr-reviewer Typer/Rich)"]
  end

  subgraph Service Layer ["FastAPI Application (apps/api)"]
    API["FastAPI Routers<br/>(reviews, health, github, guidelines, stream)"]
    Service["ReviewerService<br/>(per-review asyncio.Lock)"]
  end

  subgraph Workflow Engine ["LangGraph Review Engine"]
    DAG["StateGraph DAG<br/>(Bounded acyclic execution)"]
    Checkpointer["AsyncSqliteSaver<br/>(data/checkpoints.db)"]
  end

  subgraph Specialist Analysis ["Parallel Specialist Branching"]
    CorrectnessNode["Correctness Specialist<br/>(Logic, edge cases, nulls, boundaries)"]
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

### 2.2 Node Transition & Responsibilities Table

| Step | Node Name | Execution Type | Description & Responsibilities |
| :--- | :--- | :--- | :--- |
| 1 | `ingest_diff` | Sequential | Ingests unified diff from string, file, or GitHub REST API. Applies `redact_secrets` defense-in-depth across added, removed, and context lines before parsing hunks into `FileDiff` structures. |
| 2 | `parse_and_redact` | Conditional Router | Validates parsed hunks and checks for empty or binary diffs; routes to `empty_diff_report` or `retrieve_guidelines`. |
| 2a | `empty_diff_report` | Fast-Path Terminal | Generates clean 100/100 summary for binary/empty diffs and routes to `finish`. |
| 3 | `retrieve_guidelines` | Fan-Out Origin | Inspects modified file paths and extensions, queries ChromaDB for relevant coding guidelines, and branches concurrently to specialists. |
| 4 | `review_correctness` | Parallel Branch | Evaluates edge cases, null safety, index boundary errors, and logic defects in isolated prompt context. |
| 5 | `review_security` | Parallel Branch | Identifies OWASP vulnerabilities, command/SQL injection, directory traversal, and confirmed `[REDACTED_SECRET]` tokens. |
| 6 | `review_maintainability` | Parallel Branch | Analyzes naming, cyclomatic complexity, docstrings, typing, and duplicate logic blocks. |
| 7 | `validate_locations` | Fan-In Barrier | Synchronizes specialist outputs and runs `LocationValidator` verifying coordinates against actual modified hunk intervals (`modified_intervals`). Prunes line hallucinations and records metrics. |
| 8 | `deduplicate_and_rank` | Sequential | Deduplicates overlapping findings using location and category fingerprints; strictly sorts findings by severity rank (`critical` > `high` > `medium` > `low` > `info`). |
| 9 | `static_analysis_compare` | Sequential | Discovers local static analyzers (`ruff`, `bandit`) via `shutil.which()`. Stages files in temporary directories to correlate static alerts with LLM findings and boost confidence scores. |
| 10 | `synthesize_report` | Sequential | Synthesizes an executive narrative, health score, category breakdown, and key recommendations into Markdown. |
| 11 | `human_approval_gate` | Interrupt Barrier | Calls `interrupt()`, commits complete review state to SQLite checkpoint storage, and halts execution until approved by human operator. |
| 12 | `post_or_export` | Gated Action | Resumes past gate to execute approved actions: exports formatted markdown to disk or publishes comments to GitHub PR. Excludes findings dismissed by user in UI, re-redacts all outgoing text, and validates target PR. |
| 13 | `finish` | Terminal | Records final state, approval status, and durable records into `data/reviewer.db`. |

### 2.3 Graph Termination Proof

- **Zero Cycle Invariant:** The graph topology has strictly monotonic edge transitions and contains zero backward or loop edges.
- **Bounded Step Limit:** Any diff follows one of two deterministic paths:
  - _Empty/Binary path:_ Exactly 4 step transitions.
  - _Parallel review path:_ Exactly 11 step transitions.
- **Recursion Backstop:** Compiled with `recursion_limit=50`. Verified by automated test `test_graph_termination_bounded_steps`.

---

## 3. Server-Sent Events (SSE) Protocol & Sequence Diagram

The review service streams real-time execution progress over Server-Sent Events (`GET /api/reviews/{id}/stream`):

### 3.1 SSE Execution Sequence

```mermaid
sequenceDiagram
  autonumber
  actor User as User / Browser
  participant API as FastAPI Router
  participant Svc as ReviewerService
  participant Graph as LangGraph Engine
  participant Checkpoint as AsyncSqliteSaver

  User->>API: POST /api/reviews (diff payload)
  API->>Svc: create_review() & start background task
  API-->>User: 201 Created (ReviewView)

  User->>API: GET /api/reviews/{id}/stream (SSE)
  API->>Svc: subscribe_stream()
  Svc-->>API: SSE Stream Established

  Svc->>Graph: astream(stream_mode=["updates", "tasks"])
  Graph-->>Svc: node_start (ingest_diff)
  Svc-->>User: event: node_start

  Graph-->>Svc: node_start (specialists parallel)
  Svc-->>User: event: node_start (review_correctness)
  Svc-->>User: event: node_start (review_security)
  Svc-->>User: event: node_start (review_maintainability)

  Graph-->>Svc: finding_discovered
  Svc-->>User: event: finding_discovered (Finding)

  Graph-->>Svc: human_approval_gate interrupt
  Graph->>Checkpoint: persist checkpoint state
  Svc-->>User: event: awaiting_approval (ReviewSummary)

  Note over User,Graph: Review pauses safely. Human inspects findings in Web UI.

  User->>API: POST /api/reviews/{id}/advance (approve)
  API->>Svc: advance_review(ReviewAdvanceCommand)
  Svc->>Graph: ainvoke(Command(resume=cmd))
  Graph-->>Svc: post_or_export -> finish
  Graph-->>Svc: completed
  Svc-->>User: event: completed (summary, findings_count)
```

### 3.2 SSE Event Catalog

| Event Type | Event Model | Description |
| :--- | :--- | :--- |
| `node_start` | `NodeStartEvent` | Emitted when a workflow node begins execution (e.g. `ingest_diff`, `review_security`, `validate_locations`). |
| `finding_discovered` | `FindingDiscoveredEvent` | Emitted when a finding draft is validated against modified intervals and persisted. |
| `awaiting_approval` | `AwaitingApprovalEvent` | Emitted when execution reaches `human_approval_gate` with executive summary and proposed actions. |
| `completed` | `CompletedEvent` | Emitted when all approved post-approval export tasks finish and durable records are saved. |
| `error` | `ErrorEvent` | Emitted if an unhandled failure occurs during background graph execution. |

---

## 4. Web UI Route Catalog

The web frontend (`apps/web`) defines routes synchronized with the backend REST endpoints:

| Route Path | Page Component | Functional Purpose |
| :--- | :--- | :--- |
| `/` | `ReviewDashboardPage` | Overview dashboard displaying review history, risk badges, status filters, and New Review submission form. |
| `/reviews/:id` | `ReviewView` | Interactive review workspace: real-time SSE progress, collapsible hunk diff viewer with inline finding anchors, severity filter toggles, and human approval barrier modal. |
| `/guidelines` | `GuidelinesPage` | Repository coding standards manager: list, upload, view, and delete Markdown coding rules indexed in ChromaDB. |
| `*` | `NotFoundPage` | 404 error page for undefined routes. |

---

## 5. Security Architecture & Browser Boundary Threat Model

The API is designed as a local-first single-user tool with strict origin boundaries:

1. **Host Header Validation:**
   FastAPI verifies incoming `Host` headers against `REVIEWER_ALLOWED_HOSTS` (`localhost`, `127.0.0.1`), defeating DNS rebinding attacks.
2. **Fetch Metadata & Origin Verification (`Sec-Fetch-Site`):**
   - Rejects requests with HTTP 403 Forbidden if `Sec-Fetch-Site` is `cross-site` or `same-site`.
   - Validates `Origin` against `REVIEWER_CORS_ORIGINS`.
3. **Session Token Isolation:**
   - On startup, the backend writes a high-entropy secret to `apps/api/data/.session-token` with strict `0600` permissions.
   - Vite dev (`5173`) and preview (`4173`) proxies read the token file directly per-request and inject `X-Reviewer-Session`. The browser JavaScript runtime never has access to the token.
4. **Credential Isolation (Zero Browser Leakage):**
   - `REVIEWER_GITHUB_TOKEN` is held purely server-side.
   - `apps/web` never sends `Authorization` headers and never accesses `localStorage` or `sessionStorage`.
5. **No Direct Filesystem Input over HTTP:**
   - The REST API accepts diff contents via `ReviewCreate.diff_text` or PR parameters via `GitHubReviewCreate`. Direct filesystem paths are restricted to the local CLI.
6. **Zero-Leakage Credential Redaction:**
   - Before LLM transmission or checkpointing, `redact_secrets` scrubs credentials into `[REDACTED_SECRET]`.
   - The security specialist treats masked tokens as confirmed critical vulnerabilities without logging raw secrets.

---

## 6. REST API Endpoint Catalog

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/health` | Health diagnostic reporting database, vector store, and LLM readiness |
| `POST` | `/api/reviews` | Create review session from unified diff payload (`ReviewCreate`) |
| `POST` | `/api/github/reviews` | Fetch GitHub PR diff read-only (`GitHubReviewCreate`) and create review session |
| `GET` | `/api/reviews` | List recent review sessions ordered by `created_at DESC` |
| `GET` | `/api/reviews/{id}` | Retrieve full review details (`ReviewView`) including summary and findings |
| `GET` | `/api/reviews/{id}/files` | Retrieve parsed and redacted hunks for diff viewer (`ReviewFileView`) |
| `PATCH` | `/api/reviews/{id}/findings/{finding_id}` | Triage finding status (`open`, `accepted`, `dismissed`) |
| `POST` | `/api/reviews/{id}/advance` | Deliver `ReviewAdvanceCommand` to resume graph past human approval gate |
| `GET` | `/api/reviews/{id}/stream` | Server-Sent Events stream (`text/event-stream`) of review execution |
| `POST` | `/api/guidelines` | Upload and vectorize markdown coding guidelines in ChromaDB |
| `GET` | `/api/guidelines` | List all stored coding guidelines and rule chunk counts |
| `DELETE` | `/api/guidelines/{id}` | Delete coding guideline from SQLite and ChromaDB vector collection |
