"""Guideline management REST endpoints."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from pr_reviewer.api.deps import get_guideline_repository, get_guideline_store
from pr_reviewer.db.repositories import GuidelineRepository
from pr_reviewer.errors import GuidelineNotFoundError
from pr_reviewer.guidelines.parser import GuidelineParser
from pr_reviewer.guidelines.store import GuidelineStore
from pr_reviewer.schemas.guidelines import GuidelineCreate, GuidelineView

router = APIRouter(prefix="/api/guidelines", tags=["guidelines"])
parser = GuidelineParser()


@router.post("", response_model=GuidelineView, status_code=status.HTTP_201_CREATED)
async def create_guideline(
    payload: GuidelineCreate,
    repo: Annotated[GuidelineRepository, Depends(get_guideline_repository)],
    store: Annotated[GuidelineStore, Depends(get_guideline_store)],
) -> GuidelineView:
    """Ingest markdown coding guideline, chunk rules, and index into ChromaDB and SQLite."""
    guideline_id = str(uuid.uuid4())

    # Chunk rules from markdown content
    chunks = parser.parse(
        content=payload.content,
        guideline_id=guideline_id,
        default_title=payload.title,
        default_category=payload.category,
    )
    chunk_count = max(1, len(chunks))

    # Persist metadata to SQLite
    guideline = await repo.create_guideline(
        guideline_id=guideline_id,
        title=payload.title,
        category=payload.category.value,
        content=payload.content,
        chunk_count=chunk_count,
    )

    # Embed and upsert chunks into ChromaDB
    store.add_guideline(
        guideline_id=guideline_id,
        title=payload.title,
        category=payload.category.value,
        content=payload.content,
        chunks=chunks,
    )

    return guideline


@router.get("", response_model=list[GuidelineView])
async def list_guidelines(
    repo: Annotated[GuidelineRepository, Depends(get_guideline_repository)],
) -> list[GuidelineView]:
    """List all stored coding standards and chunk counts."""
    return await repo.list_guidelines()


@router.delete("/{id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_guideline(
    id: str,
    repo: Annotated[GuidelineRepository, Depends(get_guideline_repository)],
    store: Annotated[GuidelineStore, Depends(get_guideline_store)],
) -> Response:
    """Remove guideline from both SQLite and ChromaDB vector collection."""
    existing = await repo.get_guideline(id)
    if existing is None:
        raise GuidelineNotFoundError(id)

    await repo.delete_guideline(id)
    store.delete_guideline(id)

    return Response(status_code=status.HTTP_204_NO_CONTENT)
