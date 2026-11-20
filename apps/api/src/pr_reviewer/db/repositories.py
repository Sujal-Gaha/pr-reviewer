"""Typed repository classes for relational review persistence and findings."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

import aiosqlite

from pr_reviewer.clock import Clock, get_clock
from pr_reviewer.diff.schemas import FileDiff
from pr_reviewer.schemas.findings import (
    Finding,
    FindingCategory,
    FindingStatus,
    ReviewSummary,
    Severity,
)
from pr_reviewer.schemas.guidelines import GuidelineView
from pr_reviewer.schemas.review import ReviewStatus, ReviewView, SourceType


class ReviewRepository:
    """Relational data access for code reviews and changed files."""

    def __init__(self, conn: aiosqlite.Connection, clock: Clock | None = None) -> None:
        self.conn = conn
        self.clock = clock or get_clock()

    async def create_review(
        self,
        review_id: str,
        title: str,
        source_type: SourceType,
        raw_diff_hash: str,
        repository_id: str | None = None,
        status: ReviewStatus = "pending",
        summary_markdown: str | None = None,
        risk_score: str | None = None,
        summary_json: str | None = None,
    ) -> ReviewView:
        """Insert a new review session row and return initialized ReviewView."""
        now = self.clock.now()
        now_iso = now.isoformat()

        await self.conn.execute(
            """
            INSERT INTO reviews (
                id, repository_id, title, source_type, status,
                raw_diff_hash, summary_markdown, risk_score, summary_json,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                review_id,
                repository_id,
                title,
                source_type,
                status,
                raw_diff_hash,
                summary_markdown,
                risk_score,
                summary_json,
                now_iso,
                now_iso,
            ),
        )
        await self.conn.commit()

        parsed_summary = None
        if summary_json:
            try:
                parsed_summary = ReviewSummary.model_validate_json(summary_json)
            except Exception:
                parsed_summary = None

        return ReviewView(
            id=review_id,
            repository_id=repository_id,
            title=title,
            source_type=source_type,
            status=status,
            raw_diff_hash=raw_diff_hash,
            summary_markdown=summary_markdown,
            risk_score=risk_score,
            created_at=now,
            updated_at=now,
            findings=[],
            summary=parsed_summary,
        )

    async def get_review(self, review_id: str) -> ReviewView | None:
        """Retrieve review with findings and summary hydrated."""
        async with self.conn.execute(
            """
            SELECT id, repository_id, title, source_type, status,
                   raw_diff_hash, summary_markdown, risk_score, summary_json,
                   created_at, updated_at
            FROM reviews
            WHERE id = ?
            """,
            (review_id,),
        ) as cursor:
            row = await cursor.fetchone()

        if row is None:
            return None

        # Fetch associated findings
        finding_repo = FindingRepository(self.conn, self.clock)
        findings = await finding_repo.list_findings_by_review(review_id)

        parsed_summary = None
        if row["summary_json"]:
            try:
                parsed_summary = ReviewSummary.model_validate_json(row["summary_json"])
            except Exception:
                parsed_summary = None

        return ReviewView(
            id=row["id"],
            repository_id=row["repository_id"],
            title=row["title"],
            source_type=row["source_type"],
            status=row["status"],
            raw_diff_hash=row["raw_diff_hash"],
            summary_markdown=row["summary_markdown"],
            risk_score=row["risk_score"],
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
            findings=findings,
            summary=parsed_summary,
        )

    async def list_reviews(self, limit: int = 50) -> list[ReviewView]:
        """List recent review sessions ordered by newest first."""
        async with self.conn.execute(
            """
            SELECT id, repository_id, title, source_type, status,
                   raw_diff_hash, summary_markdown, risk_score, summary_json,
                   created_at, updated_at
            FROM reviews
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (limit,),
        ) as cursor:
            rows = await cursor.fetchall()

        results: list[ReviewView] = []
        for row in rows:
            parsed_summary = None
            if row["summary_json"]:
                try:
                    parsed_summary = ReviewSummary.model_validate_json(
                        row["summary_json"]
                    )
                except Exception:
                    parsed_summary = None

            results.append(
                ReviewView(
                    id=row["id"],
                    repository_id=row["repository_id"],
                    title=row["title"],
                    source_type=row["source_type"],
                    status=row["status"],
                    raw_diff_hash=row["raw_diff_hash"],
                    summary_markdown=row["summary_markdown"],
                    risk_score=row["risk_score"],
                    created_at=datetime.fromisoformat(row["created_at"]),
                    updated_at=datetime.fromisoformat(row["updated_at"]),
                    findings=[],
                    summary=parsed_summary,
                )
            )
        return results

    async def update_review_status(
        self,
        review_id: str,
        status: ReviewStatus,
        summary_markdown: str | None = None,
        risk_score: str | None = None,
        summary_json: str | None = None,
    ) -> None:
        """Update review status, timestamps, and optional synthesized report fields."""
        now_iso = self.clock.now().isoformat()
        updates = ["status = ?", "updated_at = ?"]
        params: list[Any] = [status, now_iso]

        if summary_markdown is not None:
            updates.append("summary_markdown = ?")
            params.append(summary_markdown)
        if risk_score is not None:
            updates.append("risk_score = ?")
            params.append(risk_score)
        if summary_json is not None:
            updates.append("summary_json = ?")
            params.append(summary_json)

        params.append(review_id)
        query = f"UPDATE reviews SET {', '.join(updates)} WHERE id = ?"

        await self.conn.execute(query, params)
        await self.conn.commit()

    async def add_review_files(self, review_id: str, files: list[FileDiff]) -> None:
        """Batch record changed files associated with this review."""
        if not files:
            return

        records = []
        for f in files:
            file_status = (
                f.status if f.status in ("added", "modified", "deleted") else "modified"
            )
            file_id = str(uuid.uuid4())
            patch_summary = f"{len(f.hunks)} hunks, +{f.additions}/-{f.deletions}"
            records.append(
                (
                    file_id,
                    review_id,
                    f.filename,
                    file_status,
                    f.additions,
                    f.deletions,
                    patch_summary,
                )
            )

        await self.conn.executemany(
            """
            INSERT INTO review_files (
                id, review_id, filename, status, additions, deletions, patch_summary
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            records,
        )
        await self.conn.commit()

    async def get_review_files(self, review_id: str) -> list[dict[str, Any]]:
        """Retrieve changed files recorded for this review."""
        async with self.conn.execute(
            """
            SELECT id, review_id, filename, status, additions, deletions, patch_summary
            FROM review_files
            WHERE review_id = ?
            """,
            (review_id,),
        ) as cursor:
            rows = await cursor.fetchall()
        return [dict(row) for row in rows]


class FindingRepository:
    """Relational data access for structured code review findings."""

    def __init__(self, conn: aiosqlite.Connection, clock: Clock | None = None) -> None:
        self.conn = conn
        self.clock = clock or get_clock()

    async def create_findings(self, review_id: str, findings: list[Finding]) -> None:
        """Batch insert findings for a review session."""
        if not findings:
            return

        records = []
        for f in findings:
            created_at_iso = (
                f.created_at.isoformat()
                if f.created_at
                else self.clock.now().isoformat()
            )
            records.append(
                (
                    f.id,
                    review_id,
                    f.file_id,
                    (
                        f.category.value
                        if isinstance(f.category, FindingCategory)
                        else str(f.category)
                    ),
                    (
                        f.severity.value
                        if isinstance(f.severity, Severity)
                        else str(f.severity)
                    ),
                    f.file_path,
                    f.line_start,
                    f.line_end,
                    f.title,
                    f.description,
                    f.suggestion,
                    f.code_snippet,
                    f.corroborated_by_tool,
                    f.status,
                    f.dedupe_fingerprint,
                    created_at_iso,
                )
            )

        await self.conn.executemany(
            """
            INSERT OR REPLACE INTO findings (
                id, review_id, file_id, category, severity, file_path,
                line_start, line_end, title, description, suggestion,
                code_snippet, corroborated_by_tool, status, dedupe_fingerprint,
                created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            records,
        )
        await self.conn.commit()

    async def list_findings_by_review(self, review_id: str) -> list[Finding]:
        """Retrieve all findings for a review, sorted by severity and line coordinates."""
        async with self.conn.execute(
            """
            SELECT id, review_id, file_id, category, severity, file_path,
                   line_start, line_end, title, description, suggestion,
                   code_snippet, corroborated_by_tool, status, dedupe_fingerprint,
                   created_at
            FROM findings
            WHERE review_id = ?
            ORDER BY line_start ASC, created_at ASC
            """,
            (review_id,),
        ) as cursor:
            rows = await cursor.fetchall()

        findings: list[Finding] = []
        for row in rows:
            findings.append(
                Finding(
                    id=row["id"],
                    review_id=row["review_id"],
                    file_id=row["file_id"],
                    category=FindingCategory(row["category"]),
                    severity=Severity(row["severity"]),
                    file_path=row["file_path"],
                    line_start=row["line_start"],
                    line_end=row["line_end"],
                    title=row["title"],
                    description=row["description"],
                    suggestion=row["suggestion"],
                    code_snippet=row["code_snippet"],
                    corroborated_by_tool=row["corroborated_by_tool"],
                    status=row["status"],
                    dedupe_fingerprint=row["dedupe_fingerprint"],
                    created_at=datetime.fromisoformat(row["created_at"]),
                )
            )
        # Sort using Severity rank descending
        findings.sort(key=lambda f: f.severity.rank, reverse=True)
        return findings

    async def update_finding_status(
        self, finding_id: str, status: FindingStatus
    ) -> None:
        """Update finding status (open, accepted, dismissed)."""
        await self.conn.execute(
            "UPDATE findings SET status = ? WHERE id = ?",
            (status, finding_id),
        )
        await self.conn.commit()


class GuidelineRepository:
    """Relational data access for coding guideline metadata."""

    def __init__(self, conn: aiosqlite.Connection, clock: Clock | None = None) -> None:
        self.conn = conn
        self.clock = clock or get_clock()

    async def create_guideline(
        self,
        guideline_id: str,
        title: str,
        category: str,
        content: str,
        chunk_count: int = 1,
    ) -> GuidelineView:
        """Insert or replace a guideline row and return GuidelineView."""
        now = self.clock.now()
        now_iso = now.isoformat()
        try:
            cat_enum = FindingCategory(category.lower())
        except ValueError:
            cat_enum = FindingCategory.MAINTAINABILITY

        await self.conn.execute(
            """
            INSERT OR REPLACE INTO guidelines (
                id, title, category, content, chunk_count, created_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (guideline_id, title, cat_enum.value, content, chunk_count, now_iso),
        )
        await self.conn.commit()

        return GuidelineView(
            id=guideline_id,
            title=title,
            category=cat_enum,
            content=content,
            chunk_count=chunk_count,
            created_at=now,
        )

    async def get_guideline(self, guideline_id: str) -> GuidelineView | None:
        """Retrieve a single guideline by ID."""
        async with self.conn.execute(
            """
            SELECT id, title, category, content, chunk_count, created_at
            FROM guidelines
            WHERE id = ?
            """,
            (guideline_id,),
        ) as cursor:
            row = await cursor.fetchone()

        if row is None:
            return None

        try:
            cat_enum = FindingCategory(row["category"])
        except ValueError:
            cat_enum = FindingCategory.MAINTAINABILITY

        return GuidelineView(
            id=row["id"],
            title=row["title"],
            category=cat_enum,
            content=row["content"],
            chunk_count=row["chunk_count"],
            created_at=datetime.fromisoformat(row["created_at"]),
        )

    async def list_guidelines(self) -> list[GuidelineView]:
        """List all guidelines ordered by creation date descending."""
        async with self.conn.execute("""
            SELECT id, title, category, content, chunk_count, created_at
            FROM guidelines
            ORDER BY created_at DESC
            """) as cursor:
            rows = await cursor.fetchall()

        results: list[GuidelineView] = []
        for row in rows:
            try:
                cat_enum = FindingCategory(row["category"])
            except ValueError:
                cat_enum = FindingCategory.MAINTAINABILITY
            results.append(
                GuidelineView(
                    id=row["id"],
                    title=row["title"],
                    category=cat_enum,
                    content=row["content"],
                    chunk_count=row["chunk_count"],
                    created_at=datetime.fromisoformat(row["created_at"]),
                )
            )
        return results

    async def delete_guideline(self, guideline_id: str) -> bool:
        """Delete guideline row. Returns True if row was deleted, False otherwise."""
        cursor = await self.conn.execute(
            "DELETE FROM guidelines WHERE id = ?",
            (guideline_id,),
        )
        await self.conn.commit()
        return cursor.rowcount > 0
