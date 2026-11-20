"""Guideline document parser chunking markdown rules into structured passages."""

import contextlib
import re
import uuid

from pr_reviewer.schemas.findings import FindingCategory, Severity
from pr_reviewer.schemas.guidelines import GuidelineChunk


class GuidelineParser:
    """Parses markdown guidelines into distinct rule passages with semantic metadata."""

    HEADING_PATTERN = re.compile(r"^(#{1,3})\s+(.+)$", re.MULTILINE)
    CATEGORY_TAG_PATTERN = re.compile(
        r"(?:\[|\bcategory:\s*)(correctness|security|maintainability)(?:\]|\b)",
        re.IGNORECASE,
    )
    SEVERITY_TAG_PATTERN = re.compile(
        r"(?:\[|\bseverity:\s*)(critical|high|medium|low|info)(?:\]|\b)",
        re.IGNORECASE,
    )

    def parse(
        self,
        content: str,
        guideline_id: str = "",
        default_title: str = "Coding Standard",
        default_category: FindingCategory = FindingCategory.MAINTAINABILITY,
    ) -> list[GuidelineChunk]:
        """Chunk a markdown document into distinct rule passages.

        Splits on Markdown headings (## or ###, or top-level # if multiple rules).
        Extracts title, category tag, and severity tag for each chunk.
        """
        raw_text = content.strip()
        if not raw_text:
            return []

        doc_id = guideline_id or str(uuid.uuid4())
        headings = list(self.HEADING_PATTERN.finditer(raw_text))

        if not headings:
            # Single unstructured document
            category, severity = self._extract_tags(raw_text, default_category)
            return [
                GuidelineChunk(
                    id=f"{doc_id}_0",
                    guideline_id=doc_id,
                    title=default_title,
                    category=category,
                    severity=severity,
                    content=raw_text,
                    metadata={"chunk_index": 0},
                )
            ]

        # Determine if first heading is a document title (# Title) and subsequent are rules (## Rule)
        first_level = len(headings[0].group(1))
        rule_headings = headings

        if (
            len(headings) > 1
            and first_level == 1
            and all(len(h.group(1)) > 1 for h in headings[1:])
        ):
            # First heading is document title
            doc_title = headings[0].group(2).strip()
            if default_title == "Coding Standard":
                default_title = doc_title
            rule_headings = headings[1:]

        chunks: list[GuidelineChunk] = []

        for i, heading in enumerate(rule_headings):
            heading_text = heading.group(2).strip()
            start_pos = heading.start()
            end_pos = (
                rule_headings[i + 1].start()
                if i + 1 < len(rule_headings)
                else len(raw_text)
            )

            chunk_content = raw_text[start_pos:end_pos].strip()
            category, severity = self._extract_tags(
                f"{heading_text}\n{chunk_content}", default_category
            )
            clean_title = self._clean_title(heading_text)

            chunks.append(
                GuidelineChunk(
                    id=f"{doc_id}_{i}",
                    guideline_id=doc_id,
                    title=clean_title or default_title,
                    category=category,
                    severity=severity,
                    content=chunk_content,
                    metadata={"chunk_index": i},
                )
            )

        return chunks

    def _extract_tags(
        self, text: str, fallback_category: FindingCategory
    ) -> tuple[FindingCategory, Severity]:
        """Detect category and severity tags from chunk text."""
        category = fallback_category
        severity = Severity.MEDIUM

        cat_match = self.CATEGORY_TAG_PATTERN.search(text)
        if cat_match:
            with contextlib.suppress(ValueError):
                category = FindingCategory(cat_match.group(1).lower())
        else:
            # Keyword heuristics
            lower_text = text.lower()
            if any(
                k in lower_text
                for k in ("vulnerability", "cve", "injection", "secret", "auth")
            ):
                category = FindingCategory.SECURITY
            elif any(
                k in lower_text
                for k in (
                    "bug",
                    "null pointer",
                    "off-by-one",
                    "logic error",
                    "exception",
                )
            ):
                category = FindingCategory.CORRECTNESS

        sev_match = self.SEVERITY_TAG_PATTERN.search(text)
        if sev_match:
            with contextlib.suppress(ValueError):
                severity = Severity(sev_match.group(1).lower())
        else:
            if category == FindingCategory.SECURITY:
                severity = Severity.HIGH
            elif category == FindingCategory.MAINTAINABILITY:
                severity = Severity.LOW

        return category, severity

    def _clean_title(self, raw_title: str) -> str:
        """Strip tag brackets and extraneous formatting from heading."""
        cleaned = self.CATEGORY_TAG_PATTERN.sub("", raw_title)
        cleaned = self.SEVERITY_TAG_PATTERN.sub("", cleaned)
        cleaned = re.sub(r"[\[\]\(\):]", " ", cleaned)
        return " ".join(cleaned.split()).strip()
