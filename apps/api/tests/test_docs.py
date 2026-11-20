"""Contract tests asserting documentation alignment for graph nodes, API routes, and settings."""

import re
from pathlib import Path

from pr_reviewer.api.app import create_app
from pr_reviewer.config import Settings
from pr_reviewer.engine.graph import build_reviewer_graph
from pr_reviewer.schemas.events import ReviewEventType

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent
README_PATH = ROOT_DIR / "README.md"
ARCHITECTURE_PATH = ROOT_DIR / "docs" / "architecture.md"
EVALUATION_PATH = ROOT_DIR / "docs" / "evaluation.md"
ENV_EXAMPLE_PATH = ROOT_DIR / "apps" / "api" / ".env.example"
ROUTES_TSX_PATH = ROOT_DIR / "apps" / "web" / "src" / "app" / "routes.tsx"


def test_graph_nodes_documented_in_architecture() -> None:
    """Every node registered in the LangGraph review engine must be documented in architecture.md."""
    assert ARCHITECTURE_PATH.exists(), f"Missing {ARCHITECTURE_PATH}"
    arch_content = ARCHITECTURE_PATH.read_text(encoding="utf-8")

    graph = build_reviewer_graph()
    registered_nodes = set(graph.nodes.keys())

    # Exclude internal framework markers if any
    workflow_nodes = {node for node in registered_nodes if not node.startswith("__")}

    missing_nodes = []
    for node in workflow_nodes:
        if f"`{node}`" not in arch_content and node not in arch_content:
            missing_nodes.append(node)

    assert not missing_nodes, f"Graph nodes not documented in docs/architecture.md: {missing_nodes}"


def test_settings_documented_in_readme() -> None:
    """Every configuration field in Settings must have its REVIEWER_* variable in README.md."""
    assert README_PATH.exists(), f"Missing {README_PATH}"
    readme_content = README_PATH.read_text(encoding="utf-8")

    settings_fields = Settings.model_fields.keys()
    missing_vars = []

    for field in settings_fields:
        env_var = f"REVIEWER_{field.upper()}"
        if env_var not in readme_content:
            missing_vars.append(env_var)

    assert not missing_vars, f"Settings environment variables missing from README.md: {missing_vars}"


def test_settings_documented_in_env_example() -> None:
    """Every configuration field in Settings must appear in apps/api/.env.example."""
    assert ENV_EXAMPLE_PATH.exists(), f"Missing {ENV_EXAMPLE_PATH}"
    env_content = ENV_EXAMPLE_PATH.read_text(encoding="utf-8")

    settings_fields = Settings.model_fields.keys()
    missing_vars = []

    for field in settings_fields:
        env_var = f"REVIEWER_{field.upper()}"
        if env_var not in env_content:
            missing_vars.append(env_var)

    assert not missing_vars, f"Settings environment variables missing from .env.example: {missing_vars}"


def test_api_endpoints_documented() -> None:
    """Every API endpoint registered in FastAPI must be documented in README.md and architecture.md."""
    readme_content = README_PATH.read_text(encoding="utf-8")
    arch_content = ARCHITECTURE_PATH.read_text(encoding="utf-8")

    app = create_app()
    openapi = app.openapi()
    api_routes: set[str] = {p for p in openapi.get("paths", {}) if p.startswith("/api")}

    missing_in_readme = []
    missing_in_arch = []

    for path in api_routes:
        if path not in readme_content:
            missing_in_readme.append(path)
        if path not in arch_content:
            missing_in_arch.append(path)

    assert not missing_in_readme, f"API endpoints missing from README.md: {missing_in_readme}"
    assert not missing_in_arch, f"API endpoints missing from architecture.md: {missing_in_arch}"


def test_sse_event_types_documented_in_architecture() -> None:
    """All SSE stream event types must be documented in docs/architecture.md."""
    arch_content = ARCHITECTURE_PATH.read_text(encoding="utf-8")
    missing_events = []

    for event_type in ReviewEventType:
        if f"`{event_type.value}`" not in arch_content and event_type.value not in arch_content:
            missing_events.append(event_type.value)

    assert not missing_events, f"SSE event types missing from architecture.md: {missing_events}"


def test_evaluation_mandatory_headings() -> None:
    """docs/evaluation.md must contain all mandatory headings matching study-tutor layout."""
    assert EVALUATION_PATH.exists(), f"Missing {EVALUATION_PATH}"
    eval_content = EVALUATION_PATH.read_text(encoding="utf-8")

    mandatory_headings = [
        "Setup",
        "Results Table",
        "What worked",
        "What failed",
        "What I would improve",
        "Limitations / sample-size caveat",
    ]

    for heading in mandatory_headings:
        pattern = rf"(?m)^#+\s+{re.escape(heading)}"
        assert re.search(pattern, eval_content), (
            f"Missing mandatory heading '{heading}' in docs/evaluation.md"
        )


def test_readme_sample_io_and_links() -> None:
    """README.md must contain Sample Input & Output with [REDACTED_SECRET] and links to docs."""
    readme_content = README_PATH.read_text(encoding="utf-8")

    # Sample input/output section assertion
    assert "Sample Input" in readme_content or "Sample input/output" in readme_content
    assert "[REDACTED_SECRET]" in readme_content

    # Required links assertion
    assert "docs/graph.svg" in readme_content
    assert "docs/architecture.md" in readme_content
    assert "docs/evaluation.md" in readme_content


def test_web_routes_documented() -> None:
    """Web routes defined in apps/web/src/app/routes.tsx must appear in README.md and architecture.md."""
    assert ROUTES_TSX_PATH.exists(), f"Missing {ROUTES_TSX_PATH}"
    routes_content = ROUTES_TSX_PATH.read_text(encoding="utf-8")

    # Match path strings like path: "reviews/:id" or path: "/" or path: "guidelines"
    route_paths = re.findall(r'path:\s*["\']([^"\']+)["\']', routes_content)

    readme_content = README_PATH.read_text(encoding="utf-8")
    arch_content = ARCHITECTURE_PATH.read_text(encoding="utf-8")

    for path in route_paths:
        normalized_path = "/" + path.lstrip("/") if path != "*" else "*"
        assert normalized_path in readme_content or path in readme_content, (
            f"Web route '{path}' missing from README.md"
        )
        assert normalized_path in arch_content or path in arch_content, (
            f"Web route '{path}' missing from architecture.md"
        )


def test_no_unredacted_secrets_in_docs() -> None:
    """Documentation files in docs/ and README.md must contain no raw API tokens or private keys."""
    # Strict secret patterns: AWS key (AKIA followed by 16 alphanumeric), GitHub personal access token
    aws_pattern = re.compile(r"\bAKIA[0-9A-Z]{16}\b")
    ghp_pattern = re.compile(r"\bghp_[a-zA-Z0-9]{36}\b")
    glpat_pattern = re.compile(r"\bglpat-[a-zA-Z0-9_-]{20}\b")

    docs_to_scan = [README_PATH, ARCHITECTURE_PATH, EVALUATION_PATH]
    for md_file in (ROOT_DIR / "docs").glob("*.md"):
        if md_file not in docs_to_scan:
            docs_to_scan.append(md_file)

    for doc_path in docs_to_scan:
        if not doc_path.exists():
            continue
        text = doc_path.read_text(encoding="utf-8")

        # Exclude historical review report which references the fixture text in audit logs
        if doc_path.name == "review-report.md":
            continue

        assert not aws_pattern.search(text), f"Found unredacted AWS key pattern in {doc_path.name}"
        assert not ghp_pattern.search(text), f"Found unredacted GitHub token pattern in {doc_path.name}"
        assert not glpat_pattern.search(text), f"Found unredacted GitLab token pattern in {doc_path.name}"


def test_deferred_features_cataloged_in_evaluation() -> None:
    """Deferred optional features must be cataloged under 'What I would improve' in evaluation.md."""
    eval_content = EVALUATION_PATH.read_text(encoding="utf-8")
    assert "What I would improve" in eval_content

    # Assert key deferred areas per DoD #11 are mentioned
    improve_section = eval_content.split("What I would improve")[1].split("##")[0]
    assert "concurrency" in improve_section.lower() or "semaphore" in improve_section.lower()
    assert "pagination" in improve_section.lower() or "cursor" in improve_section.lower()
