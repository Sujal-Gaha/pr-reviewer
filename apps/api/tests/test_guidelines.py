"""Tests for guideline parsing, vector storage, and REST API management endpoints."""

import tempfile
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

from pr_reviewer.api.app import create_app
from pr_reviewer.guidelines.parser import GuidelineParser
from pr_reviewer.guidelines.store import FakeEmbeddingFunction, GuidelineStore
from pr_reviewer.schemas.findings import FindingCategory, Severity
from pr_reviewer.service import ReviewerService


@pytest.fixture
def temp_chroma_dir() -> Iterator[Path]:
    with tempfile.TemporaryDirectory() as td:
        yield Path(td)


@pytest.fixture
def guideline_store(temp_chroma_dir: Path) -> GuidelineStore:
    return GuidelineStore(
        persist_directory=temp_chroma_dir,
        embedding_function=FakeEmbeddingFunction(dimension=64),
    )


SAMPLE_GUIDELINE_MD = """# Python Engineering Standards

## SQL Injection Prevention [security] [critical]
Never concatenate user input directly into SQL queries. Always use parameterized queries.
Example:
cursor.execute("SELECT * FROM users WHERE id = ?", (user_id,))

## Naming Conventions [maintainability] [low]
Use snake_case for functions and variables, and PascalCase for classes.
Functions should be descriptive verbs.

## Off-By-One Indexing Safeguards [correctness] [high]
Always check array bounds and range limits when slicing or indexing sequences.
"""


def test_guideline_parser_extracts_rules_and_tags() -> None:
    """GuidelineParser cleanly chunks markdown into distinct rules with semantic metadata."""
    parser = GuidelineParser()
    chunks = parser.parse(SAMPLE_GUIDELINE_MD, guideline_id="g-101")

    assert len(chunks) == 3

    # Rule 1: SQL Injection
    c1 = chunks[0]
    assert c1.guideline_id == "g-101"
    assert "SQL Injection Prevention" in c1.title
    assert c1.category == FindingCategory.SECURITY
    assert c1.severity == Severity.CRITICAL
    assert "parameterized queries" in c1.content

    # Rule 2: Naming
    c2 = chunks[1]
    assert "Naming Conventions" in c2.title
    assert c2.category == FindingCategory.MAINTAINABILITY
    assert c2.severity == Severity.LOW

    # Rule 3: Off-by-one
    c3 = chunks[2]
    assert "Off-By-One Indexing Safeguards" in c3.title
    assert c3.category == FindingCategory.CORRECTNESS
    assert c3.severity == Severity.HIGH


def test_guideline_parser_unstructured_document() -> None:
    """Documents without markdown headings are packaged into a single default chunk."""
    parser = GuidelineParser()
    raw = "Generic code advice: remember to write unit tests for edge cases."
    chunks = parser.parse(raw, guideline_id="g-plain", default_title="Generic Advice")

    assert len(chunks) == 1
    assert chunks[0].title == "Generic Advice"
    assert chunks[0].content == raw
    assert chunks[0].category == FindingCategory.MAINTAINABILITY


def test_guideline_parser_empty_content() -> None:
    """Empty or whitespace-only documents return an empty list of chunks."""
    parser = GuidelineParser()
    assert parser.parse("") == []
    assert parser.parse("   \n\t  ") == []


def test_guideline_store_add_and_query(guideline_store: GuidelineStore) -> None:
    """GuidelineStore indexes chunks and performs semantic vector search."""
    count = guideline_store.add_guideline(
        guideline_id="py-rules-1",
        title="Python Standards",
        category="maintainability",
        content=SAMPLE_GUIDELINE_MD,
    )
    assert count == 3

    # Query semantic store
    matches = guideline_store.query_guidelines(
        "parameterized queries SQL database", n_results=2
    )
    assert len(matches) > 0
    assert (
        "SQL Injection" in matches[0]["metadata"]["title"]
        or "SQL" in matches[0]["content"]
    )
    assert matches[0]["metadata"]["guideline_id"] == "py-rules-1"


def test_guideline_store_query_with_category_filter(
    guideline_store: GuidelineStore,
) -> None:
    """GuidelineStore supports category-restricted vector queries."""
    guideline_store.add_guideline(
        guideline_id="py-rules-1",
        title="Python Standards",
        category="maintainability",
        content=SAMPLE_GUIDELINE_MD,
    )

    sec_matches = guideline_store.query_guidelines(
        query_text="conventions standards",
        n_results=5,
        category="security",
    )
    for m in sec_matches:
        assert m["metadata"]["category"] == "security"


def test_guideline_store_delete_and_list(guideline_store: GuidelineStore) -> None:
    """GuidelineStore lists chunks and deletes by guideline_id."""
    guideline_store.add_guideline(
        guideline_id="g-del",
        title="Temporary Rules",
        category="maintainability",
        content="## Rule A\nSome text.",
    )
    all_chunks = guideline_store.list_guidelines()
    assert any(c["metadata"].get("guideline_id") == "g-del" for c in all_chunks)

    guideline_store.delete_guideline("g-del")
    remaining = guideline_store.list_guidelines()
    assert not any(c["metadata"].get("guideline_id") == "g-del" for c in remaining)


@pytest.mark.asyncio
async def test_guideline_api_lifecycle(tmp_path: Path) -> None:
    """Test REST API endpoints: POST /api/guidelines, GET /api/guidelines, DELETE /api/guidelines/{id}."""
    from pr_reviewer.config import Settings
    from pr_reviewer.db.database import init_db

    db_file = tmp_path / "test_guidelines.db"
    cp_file = tmp_path / "test_checkpoints.db"
    chroma_dir = tmp_path / "chroma"

    settings = Settings(database_path=str(db_file), checkpoint_path=str(cp_file))
    await init_db(str(db_file))

    store = GuidelineStore(
        persist_directory=chroma_dir,
        embedding_function=FakeEmbeddingFunction(dimension=64),
    )
    service = ReviewerService(
        settings=settings,
        db_path=db_file,
        checkpoint_path=cp_file,
        guideline_store=store,
    )
    app = create_app(service=service, settings=settings)

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        # 1. Create guideline
        create_payload = {
            "title": "API Team Standards",
            "category": "security",
            "content": SAMPLE_GUIDELINE_MD,
        }
        res_create = await client.post("/api/guidelines", json=create_payload)
        assert res_create.status_code == 201
        created_data = res_create.json()
        assert created_data["title"] == "API Team Standards"
        assert created_data["category"] == "security"
        assert created_data["chunk_count"] == 3
        guideline_id = created_data["id"]

        # 2. List guidelines
        res_list = await client.get("/api/guidelines")
        assert res_list.status_code == 200
        items = res_list.json()
        assert len(items) == 1
        assert items[0]["id"] == guideline_id
        assert items[0]["chunk_count"] == 3

        # 3. Delete guideline
        res_del = await client.delete(f"/api/guidelines/{guideline_id}")
        assert res_del.status_code == 204

        # 4. Verify list is empty
        res_list2 = await client.get("/api/guidelines")
        assert res_list2.status_code == 200
        assert len(res_list2.json()) == 0

        # 5. Delete nonexistent ID returns 404 with code guideline_not_found
        res_del_404 = await client.delete(f"/api/guidelines/{guideline_id}")
        assert res_del_404.status_code == 404
        assert res_del_404.json()["code"] == "guideline_not_found"
