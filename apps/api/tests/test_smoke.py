from fastapi.testclient import TestClient
from typer.testing import CliRunner

from pr_reviewer import __version__
from pr_reviewer.cli.main import app as cli_app
from pr_reviewer.config import get_settings


def test_settings_loaded() -> None:
    settings = get_settings()
    assert settings.ollama_model == "qwen2.5-coder:7b"
    assert settings.max_diff_size_kb == 1024


def test_cli_help() -> None:
    runner = CliRunner()
    result = runner.invoke(cli_app, ["--help"])
    assert result.exit_code == 0
    assert "AI Pull Request Reviewer" in result.stdout


def test_cli_version() -> None:
    runner = CliRunner()
    result = runner.invoke(cli_app, ["version"])
    assert result.exit_code == 0
    assert __version__ in result.stdout


def test_health_endpoint(client: TestClient) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["version"] == __version__
