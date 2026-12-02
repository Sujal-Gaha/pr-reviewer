# AI Pull Request Reviewer

An automated, high-precision code review system designed to analyze local Git diffs, commit ranges, or GitHub pull requests. It parses unified diffs, scrubs credentials into `[REDACTED_SECRET]`, runs parallel specialist analysis agents across **Correctness**, **Security**, and **Maintainability**, validates finding line citations against modified line intervals (`LocationValidator`), deduplicates findings, and generates actionable reports guarded by a persistent human-in-the-loop approval gate.

- **Architecture Blueprint:** [`docs/architecture.md`](file:///home/sujal/programming/personal/pr-reviewer/docs/architecture.md)
- **Workflow Graph Diagram:** [`docs/graph.svg`](file:///home/sujal/programming/personal/pr-reviewer/docs/graph.svg)
- **Evaluation & Benchmark Note:** [`docs/evaluation.md`](file:///home/sujal/programming/personal/pr-reviewer/docs/evaluation.md)

---

## Architecture Overview

```mermaid
flowchart TD
  subgraph Client Layer
    Browser["React 19 SPA<br/>(Vite, Tailwind v4, TanStack Query)"]
    CLI["CLI Runner<br/>(pr-reviewer)"]
  end

  subgraph API & Review Engine ["FastAPI App (uv · Python 3.13)"]
    Router["FastAPI Routers<br/>(health, reviews, github, guidelines)"]
    Service["ReviewerService<br/>(per-review asyncio.Lock)"]
    Graph["LangGraph Parallel Engine<br/>(StateGraph DAG)"]
  end

  subgraph Specialists ["Parallel Specialist Branching"]
    Correctness["Correctness Specialist<br/>(Edge cases, logic, boundary bugs)"]
    Security["Security Specialist<br/>(OWASP, injections, [REDACTED_SECRET])"]
    Maintainability["Maintainability Specialist<br/>(Complexity, typing, docstrings)"]
  end

  subgraph Storage Layer
    Checkpoints[("SQLite Checkpoints<br/>(AsyncSqliteSaver)")]
    DB[("Reviewer Relational DB<br/>(aiosqlite)")]
    Chroma[("ChromaDB<br/>(Coding Guidelines)")]
  end

  CLI --> Graph
  Browser --> Router --> Service --> Graph
  Graph --> Correctness & Security & Maintainability
  Correctness & Security & Maintainability --> LocationValidator["LocationValidator<br/>(prune line hallucinations)"]
  LocationValidator --> Deduplication["Deduplication & Ranking"]
  Deduplication --> ReportSynthesis["Report Synthesis"]
  ReportSynthesis --> HumanGate["Human Approval Gate<br/>(interrupt)"]
  HumanGate --> PostOrExport["Post / Export"]
  Graph --> Checkpoints
  Graph --> DB
```

---

## Core Features

1. **Deterministic Unified Diff Parser:** Parses hunks, computes modified line intervals (`set[tuple[int, int]]`), extracts enclosing scope headers (`@@ ... @@ symbol`), and filters out binary assets and lockfiles.
2. **Zero-Leakage Secret Redaction:** Scrubs API keys, AWS credentials, and tokens prior to LLM analysis across added, modified, and context lines. Replaces them with `[REDACTED_SECRET]` and calibrates the security specialist to treat masked tokens as confirmed critical vulnerabilities.
3. **Parallel Specialist Nodes:** Concurrently analyzes diffs across Correctness, Security, and Maintainability without cross-contamination.
4. **Programmatic Location Validation (`LocationValidator`):** Algorithmic verification ensuring every finding references an actual modified line interval, eliminating line citation hallucinations before storage.
5. **Persistent Human-in-the-Loop Gating:** Pauses execution at `human_approval_gate` using LangGraph's `interrupt()` backed by SQLite persistence (`AsyncSqliteSaver`). No external actions execute without explicit approval (`pr-reviewer resume` or interactive prompt).
6. **Rich Terminal Formatting:** Standardized color-coded severity badges (`CRITICAL`, `HIGH`, `MEDIUM`, `LOW`, `INFO`), rounded findings tables, syntax-highlighted snippets, and executive summary panels with zero markup leaks.
7. **Crash-Resilient Demo Runner:** Scripted demonstration executing a review, simulating an abrupt process kill/restart, reloading state from disk, and resuming through completion.
8. **Modern Accessible Web UI:** React 19 SPA with collapsible hunk diff viewer, inline findings anchors, severity filters, live node progress via Server-Sent Events (SSE), and a human approval barrier modal.

---

## Quickstart

### Prerequisites

- **Node.js** >= 24
- **pnpm** >= 10
- **Python** >= 3.13
- **uv** package manager
- **Ollama** (optional, for live `qwen2.5-coder:7b` reviews)

### 1. Installation & Workspace Setup

Clone the repository and run the workspace setup command:

```bash
git clone https://github.com/Sujal-Gaha/pr-reviewer.git
cd pr-reviewer
pnpm run setup
```

This installs Node dependencies, creates the Python virtual environment via `uv sync`, and initializes `.env`.

### 2. Run the Scripted Demos

Verify the complete parallel review pipeline, SQLite checkpoint durability, and process crash resilience offline:

```bash
# Offline deterministic demo using FakeReviewerModel
pnpm demo:fake

# Live Ollama review (requires Ollama running with qwen2.5-coder:7b)
pnpm demo:real

# Demo with automatic fallback to FakeReviewerModel if Ollama is absent
pnpm demo
```

### 3. Start Development Servers

Run both the FastAPI backend and React 19 frontend simultaneously:

```bash
pnpm dev
```

- **Web UI:** `http://localhost:5173`
- **FastAPI API & OpenAPI Docs:** `http://localhost:8000/docs`

---

## Workspace Command Reference

| Command             | Description                                                                                      |
| :------------------ | :----------------------------------------------------------------------------------------------- |
| `pnpm run setup`    | Bootstrap virtualenv via uv, install workspace dependencies, prepare `.env`                      |
| `pnpm dev`          | Launch FastAPI backend (`127.0.0.1:8000`) and Vite frontend (`localhost:5173`) in parallel       |
| `pnpm dev:api`      | Run FastAPI backend in reload mode                                                               |
| `pnpm dev:web`      | Run React 19 frontend Vite dev server                                                            |
| `pnpm build`        | Build all workspace packages and apps (TypeScript + Vite production bundle)                      |
| `pnpm test`         | Run backend pytest suite and frontend vitest suite                                               |
| `pnpm test:api`     | Run pytest backend tests                                                                         |
| `pnpm test:web`     | Run vitest frontend unit & accessibility tests                                                   |
| `pnpm format`       | Auto-format Python (Ruff) and frontend (Prettier) code                                           |
| `pnpm format:check` | Verify code formatting compliance across all workspaces                                          |
| `pnpm lint`         | Run static lint analysis (Ruff check + Oxlint)                                                   |
| `pnpm typecheck`    | Run static type checkers (`mypy --strict` + `tsc -b`)                                            |
| `pnpm demo:fake`    | Run 5-step restart-resilient demo with deterministic fake model on `sample_security.diff`        |
| `pnpm demo:real`    | Run demo strictly requiring live Ollama and `qwen2.5-coder:7b` (exits non-zero if unavailable)   |
| `pnpm demo`         | Run demo with live Ollama or fallback banner if Ollama is unreachable                            |
| `pnpm eval`         | Run reproducible evaluation suite ($N=3$) generating `docs/eval-results.json`                    |
| `pnpm verify:clean` | Automated clean-clone gate: clones committed `HEAD` to tempdir and executes all validation steps |
| `pnpm api-types`    | Dump FastAPI OpenAPI schema and generate synchronized TypeScript definitions                     |
| `pnpm db:reset`     | Reset SQLite relational database and ChromaDB vector storage                                     |

---

## Web UI & Route Reference

The frontend is an accessible React 19 single-page application located in `apps/web/`:

### Route Catalog

| Route          | View Component        | Description                                                                                                                                      |
| :------------- | :-------------------- | :----------------------------------------------------------------------------------------------------------------------------------------------- |
| `/`            | `ReviewDashboardPage` | Review history with status filters, risk score badges, and New Review creation form (diff paste/upload or GitHub PR URL)                         |
| `/reviews/:id` | `ReviewView`          | Live review monitor: real-time SSE node progress, risk score panel, inline hunk diff viewer with finding cards, and human approval barrier modal |
| `/guidelines`  | `GuidelinesPage`      | Repository coding guidelines manager: create, view, and delete Markdown rule documents embedded in ChromaDB                                      |
| `*`            | `NotFoundPage`        | 404 navigation recovery page                                                                                                                     |

### Serving & Security Architecture

1. **Vite Proxy Boundary:** In both dev (`pnpm dev:web`) and production preview (`vite preview`), Vite proxies `/api/*` to `127.0.0.1:8000`.
2. **Session Token Isolation:** The proxy injects the `X-Reviewer-Session` header on every request directly from `apps/api/data/.session-token`. Browser JavaScript never handles, reads, or stores session tokens or credentials (`localStorage` and `sessionStorage` are prohibited).
3. **Content Security Policy (CSP):** `vite preview` enforces strict HTTP response headers:
   `default-src 'self'; img-src 'self' data:; connect-src 'self'; style-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'`.

---

## Sample Input & Output Excerpt

### Sample Input Diff (`sample_security.diff`)

```diff
diff --git a/src/api/vulnerable_endpoint.py b/src/api/vulnerable_endpoint.py
new file mode 100644
index 0000000..f3b92a1
--- /dev/null
+++ b/src/api/vulnerable_endpoint.py
@@ -0,0 +1,32 @@
+"""Vulnerable API handler demonstrating security defects and credentials."""
+
+import os
+import sqlite3
+import subprocess
+
+# Hardcoded production credentials (scrubbed prior to LLM processing)
+AWS_ACCESS_KEY_ID = "[REDACTED_SECRET]"
+GITHUB_API_TOKEN = "[REDACTED_SECRET]"
+
+def run_diagnostic(host: str) -> str:
+    """Command injection vulnerability via unescaped shell execution."""
+    cmd = f"ping -c 1 {host}"
+    result = subprocess.check_output(cmd, shell=True, text=True)
+    return result
```

### Review Report Output Excerpt

````markdown
# AI Pull Request Review Report

- **Health Score:** 70/100
- **Overall Risk:** CRITICAL
- **Total Findings:** 4

## Executive Summary

Review completed with 4 finding(s) discovered across Security and Correctness dimensions.
Risk assessment evaluated as CRITICAL due to confirmed hardcoded credentials and command injection.

## Key Recommendations

- Extract credentials into environment variables or secrets managers.
- Replace unescaped shell command executions with argument lists and shell=False.

## Findings Details

### Finding #1: Hardcoded Secret Detected

- **Category:** Security | **Severity:** CRITICAL
- **Location:** `src/api/vulnerable_endpoint.py:8-9`
- **Description:** A confirmed hardcoded credential was detected and masked prior to transmission. Hardcoded credentials present a severe security risk.
- **Suggestion:** Extract credentials into environment variables, configuration files, or a cloud secrets manager.
- **Code Snippet:**
  ```python
  AWS_ACCESS_KEY_ID = "[REDACTED_SECRET]"
  ```
````

```

---

## Sample Datasets

The repository includes out-of-the-box synthetic diff datasets in `apps/api/sample_data/`:

| Diff File | Focus Area | Expected Findings | Target System Behavior |
| :--- | :--- | :---: | :--- |
| `sample_security.diff` | Security | 4 | Identifies `[REDACTED_SECRET]`, SQL injection, command injection, and path traversal |
| `sample_off_by_one.diff` | Correctness | 1 | Detects `range(len(items) + 1)` out-of-bounds loop boundary defect |
| `sample_resource_leak.diff` | Correctness | 1 | Detects unclosed file handle without `with` context manager |
| `sample_maintainability.diff` | Maintainability | 1 | Flags deeply nested branching, duplicated calculations, and cryptic naming |
| `sample_feature.diff` | Negative Control | 0 | Clean authentication feature; evaluates with 0 false positives |
| `sample_binary.diff` | Negative Control | 0 | PNG asset & lockfile; triggers fast-path routing to `empty_diff_report` |

---

## Configuration Reference

Settings are loaded via environment variables prefixed with `REVIEWER_` or via `.env`:

| Variable | Default | Description |
| :--- | :--- | :--- |
| `REVIEWER_OLLAMA_BASE_URL` | `http://localhost:11434` | Ollama API service endpoint URL |
| `REVIEWER_OLLAMA_MODEL` | `qwen2.5-coder:7b` | Code review specialist LLM model tag |
| `REVIEWER_LLM_TIMEOUT_SECONDS` | `60.0` | Timeout in seconds for individual LLM requests |
| `REVIEWER_LLM_MAX_RETRIES` | `2` | Maximum retry attempts on malformed JSON model output |
| `REVIEWER_LLM_NUM_CTX` | `8192` | Ollama context window token limit (`num_ctx`) per request |
| `REVIEWER_DATABASE_PATH` | `data/reviewer.db` | SQLite relational database path for reviews and findings |
| `REVIEWER_CHECKPOINT_PATH` | `data/checkpoints.db` | SQLite checkpoint database path for LangGraph checkpoints |
| `REVIEWER_CHROMA_PATH` | `data/chroma` | ChromaDB vector store directory for coding guidelines |
| `REVIEWER_EMBEDDING_MODEL` | `nomic-embed-text` | Embedding model tag for coding guideline indexing |
| `REVIEWER_EMBEDDING_TIMEOUT_SECONDS` | `120.0` | Timeout in seconds for vector embedding generation |
| `REVIEWER_MAX_DIFF_SIZE_KB` | `1024` | Maximum allowed diff upload size in kilobytes |
| `REVIEWER_CORS_ORIGINS` | `["http://localhost:5173"]` | Allowed CORS origins for API access |
| `REVIEWER_GITHUB_TOKEN` | `None` | Optional GitHub personal access token for read/write APIs |

---

## REST API & SSE Streaming Endpoints

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/health` | Diagnostic endpoint reporting SQLite, ChromaDB, and Ollama status |
| `POST` | `/api/reviews` | Create a review session from a unified diff payload (`ReviewCreate`) |
| `POST` | `/api/github/reviews` | Fetch a GitHub pull request diff read-only and launch review |
| `GET` | `/api/reviews` | List recent review sessions ordered by `created_at DESC` |
| `GET` | `/api/reviews/{id}` | Retrieve review summary and findings (`ReviewView`) |
| `GET` | `/api/reviews/{id}/files` | Retrieve parsed and redacted hunks for diff viewer (`ReviewFileView`) |
| `PATCH`| `/api/reviews/{id}/findings/{finding_id}` | Triage finding status (`open`, `accepted`, `dismissed`) |
| `POST` | `/api/reviews/{id}/advance` | Deliver `ReviewAdvanceCommand` to resume graph past human gate |
| `GET` | `/api/reviews/{id}/stream` | Server-Sent Events stream (`text/event-stream`) of review execution |
| `POST` | `/api/guidelines` | Upload and vectorize markdown coding guidelines |
| `GET` | `/api/guidelines` | List all stored coding guidelines and rule chunk counts |
| `DELETE`| `/api/guidelines/{id}` | Delete coding guideline from SQLite and ChromaDB |
```
