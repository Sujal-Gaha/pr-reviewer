# PR Reviewer API & CLI Engine

FastAPI backend, Rich CLI interface, and LangGraph parallel review engine for the **AI Pull Request Reviewer**.

---

## Architecture & Components

The backend module `pr_reviewer` is structured around modular domains:

- `pr_reviewer.diff`:
  - `parser.py`: Unified diff hunk parser, enclosing scope header extractor, and modified line interval tracker (`set[tuple[int, int]]`).
  - `redactor.py`: High-entropy credential scrubbing engine replacing secrets with `[REDACTED_SECRET]`.
  - `filters.py`: Binary, lockfile, and size limit filters.
- `pr_reviewer.llm`:
  - `protocol.py`: Typed `ReviewerModel` Protocol (`review_specialist`, `synthesize_report`).
  - `prompts.py`: Fenced specialist prompts with instructions on `[REDACTED_SECRET]`.
  - `fake.py`: Deterministic offline `FakeReviewerModel` for testing and zero-dependency execution.
  - `ollama.py`: `OllamaReviewerModel` with retries, structured JSON formatting, and timeout management.
- `pr_reviewer.engine`:
  - `state.py`: Serialized `ReviewerState` TypedDict.
  - `nodes.py`: Execution nodes (specialists, location validator, deduplicator, human approval gate).
  - `validator.py`: `LocationValidator` verifying findings reference actual modified line intervals.
  - `dedup.py`: SHA-256 fingerprint deduplication and severity ranking.
  - `graph.py`: StateGraph assembly and DAG compilation with `AsyncSqliteSaver`.
- `pr_reviewer.cli`:
  - `main.py`: Typer CLI application exposing `review`, `resume`, `check-health`, and `version`.
  - `formatter.py`: Rich terminal renderers, color-coded severity badges, diff inspection snippets, and interactive approval prompts.
- `pr_reviewer.demo`:
  - Scripted 5-step restart-resilient workflow demonstrating crash simulation and on-disk recovery.

---

## CLI Reference (`pr-reviewer`)

The CLI entrypoint is defined in `pyproject.toml` as `[project.scripts] pr-reviewer = "pr_reviewer.cli.main:main"`.

### 1. `review`
Run automated code review on a local diff file, Git revision range, or piped stdin.

```bash
uv run pr-reviewer review [TARGET] [OPTIONS]
```

**Options:**
- `TARGET`: Path to diff file, Git revision range (e.g. `HEAD~1`), or `-` for stdin.
- `--model`, `-m`: Reviewer model backend (`fake` or `ollama`). Defaults to `fake`.
- `--fake`: Boolean flag alias for `--model fake`.
- `--output`: Output format (`terminal`, `markdown`, or `json`). Defaults to `terminal`.
- `--output-file`, `-o`: File path to export Markdown or JSON report.
- `--checkpoint-path`: Path to SQLite checkpoint database (defaults to `data/checkpoints.db`).
- `--thread-id`: Session ID for checkpoint persistence.
- `--interactive`, `-i`: Prompts the user interactively at the human approval gate.
- `--auto-approve`: Automatically approves external actions and resumes through completion.

**Human Gate Gating Behavior (DoD #3):**
When run without `--auto-approve` or `--interactive`, the review pauses at the human approval gate, commits state to the SQLite checkpoint, prints the active `thread_id`, and outputs resumption instructions.

### 2. `resume`
Resume a paused review session from a checkpoint database.

```bash
uv run pr-reviewer resume <THREAD_ID> [OPTIONS]
```

**Options:**
- `<THREAD_ID>`: Identifier of paused review session.
- `--action`, `-a`: Approval action (`approve`, `reject`, or `modify`). Defaults to `approve`.
- `--approved-action`, `--approved-actions`: Allowed external actions (e.g. `export_markdown`).
- `--feedback`: Optional feedback notes or rejection reasons.
- `--checkpoint-path`: Path to SQLite checkpoint database.
- `--model`, `-m`: Reviewer model backend.
- `--output`: Output format (`terminal`, `markdown`, or `json`).
- `--output-file`, `-o`: File path to export report.

### 3. `check-health`
Verify system connectivity and storage readiness.

```bash
uv run pr-reviewer check-health
```

Checks:
- Ollama service endpoint reachability and configured model presence (`qwen2.5-coder:7b`).
- SQLite checkpoint storage file permissions and writability.
- Relational application database storage permissions and writability.

### 4. `version`
Print version and exit.

```bash
uv run pr-reviewer version
```

---

## Scripted Restart-Resilient Demo

The demo demonstrates the fault-tolerant nature of LangGraph workflows with `AsyncSqliteSaver`.

```bash
# Run with deterministic fake model (zero dependencies)
uv run python -m pr_reviewer.demo --fake

# Or run via root script
pnpm demo:fake
```

**Demo Workflow:**
1. **Ingest Diff:** Reads `sample_data/sample_feature.diff` and begins review.
2. **Execute Specialists:** Runs parallel specialist nodes and location validation until hitting `human_approval_gate` (`interrupt()`).
3. **Simulate Crash:** Closes the SQLite database connection and completely evicts the in-memory graph runtime.
4. **Restore & Resume:** Reconstructs a fresh graph instance from `data/demo_checkpoints.db`, confirms identical restored state, simulates approval, and resumes execution to `finish`.
5. **Export Report:** Renders rich terminal output and exports Markdown to `data/demo_review_report.md`.

---

## Development & Testing

```bash
# Run automated tests (93 tests)
uv run pytest

# Check code formatting & linting
uv run ruff check .
uv run ruff format --check .

# Run strict type checking
uv run mypy src tests/test_cli.py
```
