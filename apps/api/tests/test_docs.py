"""Contract tests asserting documentation alignment for graph nodes, API routes, and settings."""

from pathlib import Path

from fastapi.routing import APIRoute

from pr_reviewer.api.app import create_app
from pr_reviewer.config import Settings
from pr_reviewer.engine.graph import build_reviewer_graph
from pr_reviewer.schemas.events import ReviewEventType

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent
README_PATH = ROOT_DIR / "README.md"
ARCHITECTURE_PATH = ROOT_DIR / "docs" / "architecture.md"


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

    assert (
        not missing_nodes
    ), f"Graph nodes not documented in docs/architecture.md: {missing_nodes}"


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

    assert (
        not missing_vars
    ), f"Settings environment variables missing from README.md: {missing_vars}"


def test_api_endpoints_documented() -> None:
    """Every API endpoint registered in FastAPI must be documented in README.md and architecture.md."""
    readme_content = README_PATH.read_text(encoding="utf-8")
    arch_content = ARCHITECTURE_PATH.read_text(encoding="utf-8")

    app = create_app()
    api_routes: set[str] = set()

    for route in app.routes:
        if isinstance(route, APIRoute) and route.path.startswith("/api"):
            api_routes.add(route.path)

    missing_in_readme = []
    missing_in_arch = []

    for path in api_routes:
        if path not in readme_content:
            missing_in_readme.append(path)
        if path not in arch_content:
            missing_in_arch.append(path)

    assert (
        not missing_in_readme
    ), f"API endpoints missing from README.md: {missing_in_readme}"
    assert (
        not missing_in_arch
    ), f"API endpoints missing from architecture.md: {missing_in_arch}"


def test_sse_event_types_documented_in_architecture() -> None:
    """All SSE stream event types must be documented in docs/architecture.md."""
    arch_content = ARCHITECTURE_PATH.read_text(encoding="utf-8")
    missing_events = []

    for event_type in ReviewEventType:
        if (
            f"`{event_type.value}`" not in arch_content
            and event_type.value not in arch_content
        ):
            missing_events.append(event_type.value)

    assert (
        not missing_events
    ), f"SSE event types missing from architecture.md: {missing_events}"
