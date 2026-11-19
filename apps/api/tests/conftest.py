from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from pr_reviewer.api.app import create_app
from pr_reviewer.config import Settings
from pr_reviewer.llm.fake import FakeReviewerModel
from pr_reviewer.service import ReviewerService


@pytest.fixture
def test_settings(tmp_path: Path) -> Settings:
    return Settings(
        database_path=str(tmp_path / "test_reviewer.db"),
        checkpoint_path=str(tmp_path / "test_checkpoints.db"),
        chroma_path=str(tmp_path / "test_chroma"),
    )


@pytest.fixture
def fake_service(test_settings: Settings) -> ReviewerService:
    return ReviewerService(
        settings=test_settings,
        model=FakeReviewerModel(),
    )


@pytest.fixture
def client(
    fake_service: ReviewerService, test_settings: Settings
) -> Generator[TestClient]:
    app = create_app(service=fake_service, settings=test_settings)
    with TestClient(app) as test_client:
        yield test_client
