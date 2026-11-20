"""Automated integration tests for REST API endpoints, SSE streaming, and concurrency guards."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest

from pr_reviewer import __version__
from pr_reviewer.api.app import create_app
from pr_reviewer.config import Settings
from pr_reviewer.db.database import get_db_connection
from pr_reviewer.db.repositories import FindingRepository, ReviewRepository
from pr_reviewer.llm.fake import FakeReviewerModel
from pr_reviewer.schemas.findings import (
    Finding,
    FindingCategory,
    FindingDraft,
    Severity,
)
from pr_reviewer.service import ReviewerService

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def clean_diff() -> str:
    return (FIXTURES_DIR / "clean.diff").read_text()


@pytest.fixture
def security_diff() -> str:
    return (FIXTURES_DIR / "security_leak.diff").read_text()


@pytest.fixture
async def api_client(tmp_path: Path) -> AsyncIterator[httpx.AsyncClient]:
    """Provide httpx.AsyncClient connected to test application with isolated SQLite databases."""
    db_path = str(tmp_path / "test_reviewer.db")
    cp_path = str(tmp_path / "test_checkpoints.db")
    settings = Settings(
        database_path=db_path,
        checkpoint_path=cp_path,
        chroma_path=str(tmp_path / "test_chroma"),
    )
    service = ReviewerService(settings=settings, model=FakeReviewerModel())
    app = create_app(service=service, settings=settings)

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        yield client


async def test_health_endpoint(api_client: httpx.AsyncClient) -> None:
    """GET /api/health returns 200 OK with database connectivity status."""
    res = await api_client.get("/api/health")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] in ("ok", "degraded")
    assert data["version"] == __version__
    assert data["database"] == "connected"
    assert "model" in data


async def test_full_review_lifecycle(
    api_client: httpx.AsyncClient, clean_diff: str
) -> None:
    """Full review lifecycle: create review, await approval gate, advance with approval, complete."""
    # 1. Initiate review via POST /api/reviews
    payload = {"raw_diff": clean_diff, "title": "Add feature clean"}
    create_res = await api_client.post("/api/reviews", json=payload)
    assert create_res.status_code == 201
    created = create_res.json()
    review_id = created["id"]
    assert created["title"] == "Add feature clean"
    assert created["status"] in ("pending", "analyzing")

    # 2. Poll until review pauses at human approval gate
    for _ in range(50):
        get_res = await api_client.get(f"/api/reviews/{review_id}")
        assert get_res.status_code == 200
        review = get_res.json()
        if review["status"] == "awaiting_approval":
            break
        await asyncio.sleep(0.05)

    assert review["status"] == "awaiting_approval"
    assert review["risk_score"] is not None
    assert "summary" in review and review["summary"] is not None
    assert isinstance(review["findings"], list)

    # 3. Advance paused review via POST /api/reviews/{id}/advance
    advance_cmd = {
        "action": "approve",
        "approved_actions": ["export_markdown"],
        "feedback": "LGTM",
    }
    adv_res = await api_client.post(
        f"/api/reviews/{review_id}/advance", json=advance_cmd
    )
    assert adv_res.status_code == 200
    completed = adv_res.json()
    assert completed["status"] == "completed"

    # 4. Verify completed state via GET /api/reviews/{id}
    final_res = await api_client.get(f"/api/reviews/{review_id}")
    assert final_res.status_code == 200
    assert final_res.json()["status"] == "completed"


async def test_stream_review_events(
    api_client: httpx.AsyncClient, clean_diff: str
) -> None:
    """GET /api/reviews/{id}/stream streams node progress and findings as Server-Sent Events."""
    # 1. Create review
    create_res = await api_client.post(
        "/api/reviews", json={"raw_diff": clean_diff, "title": "Stream Test PR"}
    )
    assert create_res.status_code == 201
    review_id = create_res.json()["id"]

    # 2. Wait briefly for analysis to execute
    for _ in range(50):
        check = await api_client.get(f"/api/reviews/{review_id}")
        if check.json()["status"] == "awaiting_approval":
            break
        await asyncio.sleep(0.05)

    # 3. Connect to SSE stream
    stream_res = await api_client.get(f"/api/reviews/{review_id}/stream")
    assert stream_res.status_code == 200
    assert "text/event-stream" in stream_res.headers.get("content-type", "")

    lines = stream_res.text.splitlines()
    event_names = [
        line.removeprefix("event: ").strip()
        for line in lines
        if line.startswith("event:")
    ]

    assert "node_start" in event_names
    assert "awaiting_approval" in event_names


async def test_list_reviews(api_client: httpx.AsyncClient, clean_diff: str) -> None:
    """GET /api/reviews returns collection of recent reviews."""
    post_res = await api_client.post(
        "/api/reviews", json={"raw_diff": clean_diff, "title": "List PR"}
    )
    review_id = post_res.json()["id"]

    list_res = await api_client.get("/api/reviews")
    assert list_res.status_code == 200
    reviews = list_res.json()
    assert isinstance(reviews, list)
    assert any(r["id"] == review_id for r in reviews)


async def test_per_review_concurrency_lock_409(tmp_path: Path, clean_diff: str) -> None:
    """Overlapping concurrent operations on the same review_id raise HTTP 409 Conflict."""
    db_path = str(tmp_path / "test_reviewer.db")
    cp_path = str(tmp_path / "test_checkpoints.db")
    settings = Settings(
        database_path=db_path,
        checkpoint_path=cp_path,
        chroma_path=str(tmp_path / "test_chroma"),
    )
    service = ReviewerService(settings=settings, model=FakeReviewerModel())
    app = create_app(service=service, settings=settings)

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        create_res = await client.post(
            "/api/reviews", json={"raw_diff": clean_diff, "title": "Lock Test"}
        )
        review_id = create_res.json()["id"]

        # Wait for awaiting_approval
        for _ in range(50):
            c = await client.get(f"/api/reviews/{review_id}")
            if c.json()["status"] == "awaiting_approval":
                break
            await asyncio.sleep(0.05)

        # Manually hold lock for review_id to simulate long-running concurrent operation
        lock = service._get_or_create_lock(review_id)
        await lock.acquire()
        try:
            # Concurrent call must be rejected with 409 Conflict
            conflict_res = await client.post(
                f"/api/reviews/{review_id}/advance",
                json={"action": "approve"},
            )
            assert conflict_res.status_code == 409
            data = conflict_res.json()
            assert data["code"] == "review_conflict"
            assert "currently processing another operation" in data["detail"]
        finally:
            lock.release()


async def test_not_found_error_envelope_404(api_client: httpx.AsyncClient) -> None:
    """Requesting non-existent review returns standardized 404 Not Found error envelope."""
    non_existent = "00000000-0000-0000-0000-000000000000"
    res = await api_client.get(f"/api/reviews/{non_existent}")
    assert res.status_code == 404
    data = res.json()
    assert data["code"] == "not_found"
    assert "Review not found" in data["detail"]


async def test_validation_error_envelope_422(api_client: httpx.AsyncClient) -> None:
    """Invalid payload returns standardized 422 Unprocessable Entity error envelope."""
    res = await api_client.post("/api/reviews", json={"title": "Missing Diff"})
    assert res.status_code == 422
    data = res.json()
    assert data["code"] == "validation_error"
    assert "detail" in data


async def test_advance_when_not_awaiting_approval_400(
    api_client: httpx.AsyncClient, clean_diff: str
) -> None:
    """Advancing a review that is not in awaiting_approval returns 400 Bad Request."""
    create_res = await api_client.post(
        "/api/reviews", json={"raw_diff": clean_diff, "title": "State Test"}
    )
    review_id = create_res.json()["id"]

    # Wait for completion lifecycle
    for _ in range(50):
        c = await api_client.get(f"/api/reviews/{review_id}")
        if c.json()["status"] == "awaiting_approval":
            break
        await asyncio.sleep(0.05)

    # First advance -> completes
    adv_res = await api_client.post(
        f"/api/reviews/{review_id}/advance", json={"action": "approve"}
    )
    assert adv_res.status_code == 200

    # Second advance on completed review -> 400 invalid_state
    invalid_adv = await api_client.post(
        f"/api/reviews/{review_id}/advance", json={"action": "approve"}
    )
    assert invalid_adv.status_code == 400
    assert invalid_adv.json()["code"] == "invalid_state"


async def test_empty_diff_review(api_client: httpx.AsyncClient) -> None:
    """Empty diff routes straight to completion without requiring human gate approval."""
    create_res = await api_client.post(
        "/api/reviews", json={"raw_diff": "", "title": "Empty Diff PR"}
    )
    assert create_res.status_code == 201
    review_id = create_res.json()["id"]

    for _ in range(50):
        c = await api_client.get(f"/api/reviews/{review_id}")
        if c.json()["status"] == "completed":
            break
        await asyncio.sleep(0.05)

    final_res = await api_client.get(f"/api/reviews/{review_id}")
    assert final_res.status_code == 200
    assert final_res.json()["status"] == "completed"


async def test_sqlite_referential_integrity(tmp_path: Path) -> None:
    """SQLite foreign keys (PRAGMA foreign_keys = ON) enforce cascade deletion."""
    db_path = str(tmp_path / "test_fk.db")
    async with get_db_connection(db_path) as conn:
        schema_sql = (
            Path(__file__).parent.parent / "src/pr_reviewer/db/schema.sql"
        ).read_text()
        await conn.executescript(schema_sql)

        repo = ReviewRepository(conn)
        finding_repo = FindingRepository(conn)

        review_id = "test-fk-review"
        await repo.create_review(
            review_id=review_id,
            title="FK Test",
            source_type="local_diff",
            raw_diff_hash="hash123",
        )

        draft = FindingDraft(
            category=FindingCategory.CORRECTNESS,
            severity=Severity.HIGH,
            file_path="main.py",
            line_start=1,
            line_end=2,
            title="Bug",
            description="Null pointer",
        )
        finding = Finding.from_draft(draft, review_id=review_id)
        await finding_repo.create_findings(review_id, [finding])

        # Verify finding exists
        findings_before = await finding_repo.list_findings_by_review(review_id)
        assert len(findings_before) == 1

        # Delete parent review
        await conn.execute("DELETE FROM reviews WHERE id = ?", (review_id,))
        await conn.commit()

        # Cascade should have deleted dependent finding
        findings_after = await finding_repo.list_findings_by_review(review_id)
        assert len(findings_after) == 0
