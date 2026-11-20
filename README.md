# AI Pull Request Reviewer

An automated, high-precision code review system designed to analyze local Git diffs, commit ranges, or pull requests. It parses unified diffs, scrubs credentials, runs parallel specialist analysis agents across **Correctness**, **Security**, and **Maintainability**, validates finding line citations against modified line intervals (`LocationValidator`), deduplicates findings, and generates actionable reports guarded by a persistent human-in-the-loop approval gate.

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
    Correctness["Correctness Specialist<br/>(Edge cases, logic, null safety)"]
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
2. **Zero-Leakage Secret Redaction:** Scrubs API keys, AWS credentials, and tokens prior to LLM analysis. Replaces them with `[REDACTED_SECRET]` and calibrates the security specialist to treat masked tokens as confirmed critical vulnerabilities.
3. **Parallel Specialist Nodes:** Concurrently analyzes diffs across Correctness, Security, and Maintainability without cross-contamination.
4. **Programmatic Location Validation (`LocationValidator`):** Algorithmic verification ensuring every finding references an actual modified line interval, eliminating line citation hallucinations before storage.
5. **Persistent Human-in-the-Loop Gating:** Pauses execution at `human_approval_gate` using LangGraph's `interrupt()` backed by SQLite persistence (`AsyncSqliteSaver`). No external actions execute without explicit approval (`pr-reviewer resume` or interactive prompt).
6. **Rich Terminal Formatting:** Standardized color-coded severity badges (`CRITICAL`, `HIGH`, `MEDIUM`, `LOW`, `INFO`), rounded findings tables, syntax-highlighted snippets, and executive summary panels.
7. **Crash-Resilient Demo Runner:** Scripted demonstration executing a review, simulating an abrupt process kill/restart, reloading state from disk, and resuming through completion.

---

## Quickstart

### Prerequisites

- **Node.js** >= 24
- **pnpm** >= 10
- **Python** >= 3.13
- **uv** package manager

### 1. Installation & Setup

Clone the repository and run the workspace setup command:

```bash
git clone https://github.com/Sujal-Gaha/pr-reviewer.git
cd pr-reviewer
pnpm run setup
```

This installs Node dependencies, creates the Python virtual environment via `uv sync`, and initialises `.env`.

### 2. Run the Scripted Demo

Verify the entire engine, SQLite checkpointing, and process crash resilience without any external dependencies:

```bash
pnpm demo:fake
```

To run with live Ollama (`qwen2.5-coder:7b`):

```bash
pnpm demo
```

---

## CLI Usage (`pr-reviewer`)

The project exposes the `pr-reviewer` command line tool installed via `uv`.

### 1. Health Diagnostics

Inspect connectivity to Ollama, model readiness, and SQLite database storage:

```bash
# From workspace root
pnpm --filter @pr-reviewer/api run pr-reviewer check-health

# Or from apps/api directly
cd apps/api
uv run pr-reviewer check-health
```

### 2. Reviewing Pull Request Diffs

Run code reviews on local diff files, Git revision ranges, or piped stdin:

```bash
# Review a local diff file (offline fake model)
uv run pr-reviewer review sample_data/sample_feature.diff --model fake

# Review diff piped via stdin
git diff HEAD~1 | uv run pr-reviewer review - --model fake

# Review directly against a Git revision target
uv run pr-reviewer review HEAD~1 --model fake

# Review interactively with human gate prompt in terminal
uv run pr-reviewer review sample_data/sample_security.diff --interactive --model fake

# Export output to Markdown or JSON file
uv run pr-reviewer review sample_data/sample_feature.diff --auto-approve --output markdown -o report.md
```

### 3. Resuming Paused Sessions (Human Gate)

When a review is executed non-interactively without `--auto-approve`, it halts safely at the human approval gate, prints the session `thread_id`, and saves checkpoint state to disk.

Resume and approve the session using:

```bash
uv run pr-reviewer resume <thread_id> --action approve --approved-action export_markdown
```

Or reject with feedback:

```bash
uv run pr-reviewer resume <thread_id> --action reject --feedback "Requires refactoring before merge"
```

### 4. Version Check

```bash
uv run pr-reviewer version
```

---

## Sample Datasets

Out-of-the-box diff datasets are provided in `apps/api/sample_data/`:

| File                   | Description                                          | Target Behavior                                                            |
| :--------------------- | :--------------------------------------------------- | :------------------------------------------------------------------------- |
| `sample_feature.diff`  | Python `AuthService` and TypeScript formatters       | Clean code additions, zero false positives                                 |
| `sample_security.diff` | Hardcoded AWS keys, SQL injection, command injection | Credential redaction to `[REDACTED_SECRET]` and Critical security findings |
| `sample_binary.diff`   | PNG image asset and lockfile modifications           | Fast-path routing to `empty_diff_report`                                   |

---

## Workspace Command Reference

| Command          | Description                                                     |
| :--------------- | :-------------------------------------------------------------- |
| `pnpm run setup` | Bootstrap virtualenv, install dependencies, prepare `.env`      |
| `pnpm demo:fake` | Run 5-step restart-resilient demo with deterministic fake model |
| `pnpm demo`      | Run scripted demo with local Ollama (`qwen2.5-coder:7b`)        |
| `pnpm test`      | Run all backend (`pytest`) and frontend (`vitest`) unit tests   |
| `pnpm lint`      | Run code quality linters (`ruff` and `oxlint`)                  |
| `pnpm typecheck` | Run static type analyzers (`mypy --strict` and `tsc`)           |

---

## REST API & SSE Event Streaming Reference

FastAPI application exposes production endpoints for review orchestration, status inspection, and real-time streaming:

| Method | Endpoint              | Description                                                                                                        |
| :----- | :-------------------- | :----------------------------------------------------------------------------------------------------------------- |
| `GET`  | `/api/health`         | Readiness diagnostic reporting SQLite connectivity, Ollama reachability, model, and version                        |
| `POST` | `/api/reviews`        | Create review session from unified diff payload (`ReviewCreate`) and launch background analysis                    |
| `POST` | `/api/github/reviews` | Ingest GitHub Pull Request read-only (`GitHubReviewCreate`), persist review session, and start background analysis |
| `GET`  | `/api/reviews`        | List recent review sessions ordered by newest first                                                                |

| `GET` | `/api/reviews/{id}` | Retrieve full review details (`ReviewView`) including summary and structured findings |
| `POST` | `/api/reviews/{id}/advance` | Resume paused review at `human_approval_gate` via `ReviewAdvanceCommand` (approve/reject/modify) |
| `GET` | `/api/reviews/{id}/stream` | Server-Sent Events (`text/event-stream`) streaming real-time node progress and discovered findings |
| `POST` | `/api/guidelines` | Ingest markdown coding guidelines, chunk rules, and index into ChromaDB and SQLite |
| `GET` | `/api/guidelines` | List all stored coding standards and chunk counts |
| `DELETE` | `/api/guidelines/{id}` | Delete coding guideline from SQLite and ChromaDB vector collection |

---

## Configuration

Settings are configured via environment variables prefixed with `REVIEWER_` or via `.env`:

| Variable                             | Default                     | Description                                               |
| :----------------------------------- | :-------------------------- | :-------------------------------------------------------- |
| `REVIEWER_OLLAMA_BASE_URL`           | `http://localhost:11434`    | Ollama service endpoint URL                               |
| `REVIEWER_OLLAMA_MODEL`              | `qwen2.5-coder:7b`          | Code review LLM model tag                                 |
| `REVIEWER_LLM_TIMEOUT_SECONDS`       | `60.0`                      | Timeout for individual model calls                        |
| `REVIEWER_LLM_MAX_RETRIES`           | `2`                         | Number of retry attempts on malformed JSON                |
| `REVIEWER_CHECKPOINT_PATH`           | `data/checkpoints.db`       | SQLite checkpoint storage database                        |
| `REVIEWER_DATABASE_PATH`             | `data/reviewer.db`          | Relational application database                           |
| `REVIEWER_CHROMA_PATH`               | `data/chroma`               | ChromaDB vector store directory for guidelines            |
| `REVIEWER_EMBEDDING_MODEL`           | `nomic-embed-text`          | Embedding model tag for coding guidelines                 |
| `REVIEWER_EMBEDDING_TIMEOUT_SECONDS` | `120.0`                     | Timeout for ChromaDB embedding generation                 |
| `REVIEWER_MAX_DIFF_SIZE_KB`          | `1024`                      | Maximum allowable diff file size                          |
| `REVIEWER_CORS_ORIGINS`              | `["http://localhost:5173"]` | Allowed CORS origins for browser web application          |
| `REVIEWER_GITHUB_TOKEN`              | `None`                      | Optional GitHub personal access token for read/write APIs |
