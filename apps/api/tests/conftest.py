from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from pr_reviewer.config import Settings
from pr_reviewer.main import create_app


@pytest.fixture
def test_settings(tmp_path: Path) -> Settings:
    return Settings(
        database_path=str(tmp_path / "test_reviewer.db"),
        checkpoint_path=str(tmp_path / "test_checkpoints.db"),
        chroma_path=str(tmp_path / "test_chroma"),
    )


@pytest.fixture
def client() -> Generator[TestClient]:
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client
