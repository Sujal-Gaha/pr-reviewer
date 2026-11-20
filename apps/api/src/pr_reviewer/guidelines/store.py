"""Vector guideline store backed by ChromaDB and semantic embeddings."""

import contextlib
import hashlib
import logging
import math
import os
import re
from pathlib import Path
from typing import Any, cast

import chromadb
import httpx
from chromadb.api import ClientAPI
from chromadb.api.types import Documents, EmbeddingFunction, Embeddings

from pr_reviewer.guidelines.parser import GuidelineParser
from pr_reviewer.schemas.findings import FindingCategory, Severity
from pr_reviewer.schemas.guidelines import GuidelineChunk

logger = logging.getLogger(__name__)


class FakeEmbeddingFunction(EmbeddingFunction[Documents]):
    """Deterministic hash-based embedding function for zero-dependency offline tests."""

    def __init__(self, dimension: int = 128) -> None:
        self.dimension = dimension

    def __call__(self, input: Documents) -> Embeddings:
        embeddings: list[list[float]] = []
        for text in input:
            words = re.findall(r"\w+", text.lower())
            vec = [0.0] * self.dimension
            for w in words:
                h = (
                    int(hashlib.md5(w.encode("utf-8")).hexdigest()[:8], 16)
                    % self.dimension
                )
                vec[h] += 1.0
            norm = math.sqrt(sum(x * x for x in vec)) or 1.0
            embeddings.append([x / norm for x in vec])
        return cast(Embeddings, embeddings)

    @staticmethod
    def name() -> str:
        return "fake_embedding_function"

    def get_config(self) -> dict[str, Any]:
        return {"dimension": self.dimension}

    @staticmethod
    def build_from_config(config: dict[str, Any]) -> "FakeEmbeddingFunction":
        return FakeEmbeddingFunction(dimension=config.get("dimension", 128))


class OllamaEmbeddingFunctionWrapper(EmbeddingFunction[Documents]):
    """Chroma embedding function delegating to local Ollama nomic-embed-text embeddings."""

    def __init__(
        self,
        base_url: str = "http://localhost:11434",
        model_name: str = "nomic-embed-text",
        timeout_seconds: float = 120.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model_name = model_name
        self.timeout_seconds = timeout_seconds

    def __call__(self, input: Documents) -> Embeddings:
        embeddings: list[list[float]] = []
        with httpx.Client(
            base_url=self.base_url, timeout=self.timeout_seconds
        ) as client:
            for text in input:
                try:
                    resp = client.post(
                        "/api/embeddings",
                        json={"model": self.model_name, "prompt": text},
                    )
                    resp.raise_for_status()
                    data = resp.json()
                    embedding = data.get("embedding", [])
                    embeddings.append(embedding)
                except Exception as exc:
                    logger.warning(
                        "Ollama embedding failed for text snippet: %s; falling back to zero vector",
                        exc,
                    )
                    embeddings.append([0.0] * 768)
        return cast(Embeddings, embeddings)

    @staticmethod
    def name() -> str:
        return "ollama_embedding_function"

    def get_config(self) -> dict[str, Any]:
        return {
            "base_url": self.base_url,
            "model_name": self.model_name,
            "timeout_seconds": self.timeout_seconds,
        }

    @staticmethod
    def build_from_config(config: dict[str, Any]) -> "OllamaEmbeddingFunctionWrapper":
        return OllamaEmbeddingFunctionWrapper(
            base_url=config.get("base_url", "http://localhost:11434"),
            model_name=config.get("model_name", "nomic-embed-text"),
            timeout_seconds=config.get("timeout_seconds", 120.0),
        )


class GuidelineStore:
    """Manages coding guideline persistence and vector similarity retrieval via ChromaDB."""

    DEFAULT_COLLECTION_NAME = "pr_reviewer_guidelines"

    def __init__(
        self,
        persist_directory: str | Path | None = None,
        collection_name: str = DEFAULT_COLLECTION_NAME,
        embedding_function: EmbeddingFunction[Documents] | None = None,
        client: ClientAPI | None = None,
        parser: GuidelineParser | None = None,
    ) -> None:
        self.collection_name = collection_name
        self.parser = parser or GuidelineParser()

        # Resolve embedding function: default to deterministic FakeEmbeddingFunction
        # when running in tests or when fake model is active, avoiding default ONNX downloads
        if embedding_function is not None:
            self.embedding_function = embedding_function
        elif (
            os.environ.get("REVIEWER_USE_FAKE_MODEL", "").lower()
            in ("true", "1", "yes")
            or "PYTEST_CURRENT_TEST" in os.environ
        ):
            self.embedding_function = FakeEmbeddingFunction()
        else:
            # Default to FakeEmbeddingFunction for safe offline execution unless explicitly overridden
            self.embedding_function = FakeEmbeddingFunction()

        # Initialize Chroma client
        if client is not None:
            self.client = client
        elif persist_directory:
            persist_path = Path(persist_directory)
            persist_path.mkdir(parents=True, exist_ok=True)
            self.client = chromadb.PersistentClient(path=str(persist_path))
        else:
            self.client = chromadb.EphemeralClient()

        self.collection = self.client.get_or_create_collection(
            name=self.collection_name,
            embedding_function=cast(Any, self.embedding_function),
        )

    def add_guideline(
        self,
        guideline_id: str,
        title: str,
        category: str,
        content: str,
        chunks: list[GuidelineChunk] | None = None,
    ) -> int:
        """Parse, embed, and store guideline rule chunks into ChromaDB."""
        try:
            cat_enum = FindingCategory(category.lower())
        except ValueError:
            cat_enum = FindingCategory.MAINTAINABILITY

        rule_chunks = chunks or self.parser.parse(
            content=content,
            guideline_id=guideline_id,
            default_title=title,
            default_category=cat_enum,
        )

        if not rule_chunks:
            return 0

        ids: list[str] = []
        documents: list[str] = []
        metadatas: list[dict[str, str | int | float | bool]] = []

        for chunk in rule_chunks:
            ids.append(chunk.id)
            documents.append(chunk.content)

            meta: dict[str, str | int | float | bool] = {
                "guideline_id": str(guideline_id),
                "title": str(chunk.title),
                "category": (
                    chunk.category.value
                    if isinstance(chunk.category, FindingCategory)
                    else str(chunk.category)
                ),
                "severity": (
                    chunk.severity.value
                    if isinstance(chunk.severity, Severity)
                    else str(chunk.severity)
                ),
            }
            # Only add primitive values to satisfy Chroma metadata constraints
            for k, v in chunk.metadata.items():
                if isinstance(v, (str, int, float, bool)):
                    meta[k] = v

            metadatas.append(meta)

        self.collection.upsert(
            ids=ids,
            documents=documents,
            metadatas=cast(Any, metadatas),
        )
        return len(rule_chunks)

    def query_guidelines(
        self,
        query_text: str,
        n_results: int = 5,
        category: str | None = None,
    ) -> list[dict[str, Any]]:
        """Query semantic store for guidelines matching search query or file context."""
        total_items = self.collection.count()
        if total_items == 0 or not query_text.strip():
            return []

        limit = min(n_results, total_items)
        where_filter: dict[str, Any] | None = None
        if category:
            where_filter = {"category": category}

        results = self.collection.query(
            query_texts=[query_text],
            n_results=limit,
            where=where_filter,
        )

        matched: list[dict[str, Any]] = []
        ids_batch = results.get("ids", [])
        if ids_batch and ids_batch[0]:
            chunk_ids = ids_batch[0]
            docs_batch = results.get("documents", [])
            docs = docs_batch[0] if docs_batch and docs_batch[0] else []
            metas_batch = results.get("metadatas", [])
            metas = metas_batch[0] if metas_batch and metas_batch[0] else []
            dists_batch = results.get("distances", [])
            distances = dists_batch[0] if dists_batch and dists_batch[0] else []

            for i, chunk_id in enumerate(chunk_ids):
                matched.append(
                    {
                        "id": chunk_id,
                        "content": docs[i] if i < len(docs) else "",
                        "metadata": metas[i] if i < len(metas) else {},
                        "distance": distances[i] if i < len(distances) else 0.0,
                    }
                )

        return matched

    def list_guidelines(self) -> list[dict[str, Any]]:
        """List all indexed guideline chunks from ChromaDB."""
        data = self.collection.get()
        items: list[dict[str, Any]] = []
        ids = data.get("ids", [])
        docs = data.get("documents", []) or []
        metas = data.get("metadatas", []) or []

        for i, chunk_id in enumerate(ids):
            items.append(
                {
                    "id": chunk_id,
                    "content": docs[i] if i < len(docs) else "",
                    "metadata": metas[i] if i < len(metas) else {},
                }
            )
        return items

    def delete_guideline(self, guideline_id: str) -> None:
        """Delete all rule chunks belonging to a guideline document."""
        self.collection.delete(where={"guideline_id": guideline_id})

    def reset(self) -> None:
        """Clear all stored guidelines."""
        with contextlib.suppress(Exception):
            self.client.delete_collection(self.collection_name)
        self.collection = self.client.get_or_create_collection(
            name=self.collection_name,
            embedding_function=cast(Any, self.embedding_function),
        )
