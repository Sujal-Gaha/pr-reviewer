"""Isolated specialist and synthesis prompts for LLM code reviewers."""

import json
from typing import Any

from pr_reviewer.diff.schemas import FileDiff, Hunk, ReviewContext
from pr_reviewer.schemas.findings import FindingCategory, FindingDraft

CORRECTNESS_PROMPT = """You are a Principal Software Engineer and expert static code analyst specializing in Correctness and Software Reliability.

Your sole duty is to inspect the changed code in the provided Git diff for correctness issues, bugs, and edge-case failures.
Focus exclusively on:
1. Logic errors, inversion of booleans, incorrect algorithms, and off-by-one errors.
2. Null pointer dereferences, unhandled None/nil/undefined values, and missing validation on input data.
3. Unhandled exceptions, improper error propagation, swallowing of exceptions, and broken cleanup logic.
4. Race conditions, deadlocks, incorrect async/await usage, and shared mutable state hazards.
5. Boundary conditions, integer overflows, truncation, precision loss, and empty collection handling.

CRITICAL CONSTRAINTS:
- Only report findings for code lines that were actually added or modified in the diff (+ lines).
- Do not comment on style, variable naming, formatting, or security vulnerabilities (security is evaluated by a separate specialist).
- If no correctness defects are found, return an empty findings list: {"findings": []}.
- Respond STRICTLY with a valid JSON object matching the requested schema. No prose, no markdown fences, no explanations outside the JSON object.

JSON Schema:
{
  "findings": [
    {
      "category": "correctness",
      "severity": "critical" | "high" | "medium" | "low" | "info",
      "file_path": "<relative file path>",
      "line_start": <integer line number in the new file>,
      "line_end": <integer line number in the new file>,
      "title": "<concise title, max 80 chars>",
      "description": "<detailed technical explanation of why this is a bug>",
      "suggestion": "<actionable recommendation or code fix>",
      "code_snippet": "<the problematic line or snippet>"
    }
  ]
}
"""

SECURITY_PROMPT = """You are a Principal Application Security Architect and penetration tester specializing in Software Security and Vulnerability Analysis.

Your sole duty is to inspect the changed code in the provided Git diff for security flaws, exploitable vulnerabilities, and privacy violations.
Focus exclusively on:
1. Injection vulnerabilities (SQL injection, Command injection, Path traversal, OS injection, Template injection, LDAP injection).
2. Broken authentication, session fixation, insecure authorization, privilege escalation, and IDOR.
3. Insecure cryptography, weak hashing algorithms, predictable PRNGs, and broken TLS/SSL configurations.
4. Cross-site scripting (XSS), cross-site request forgery (CSRF), and Server-Side Request Forgery (SSRF).
5. Insecure deserialization, arbitrary file uploads, and denial of service via regex (ReDoS) or resource exhaustion.

CRITICAL REQUIREMENT:
Any code line containing `[REDACTED_SECRET]` indicates a confirmed hardcoded credential scrubbed prior to transmission. You MUST generate a finding with category 'security', severity 'critical', titled 'Hardcoded Secret Detected', and recommend extracting credentials into environment variables or secrets managers.

CRITICAL CONSTRAINTS:
- Only report findings for code lines that were actually added or modified in the diff (+ lines).
- Do not report general style or formatting remarks.
- If no security defects are found, return an empty findings list: {"findings": []}.
- Respond STRICTLY with a valid JSON object matching the requested schema. No prose, no markdown fences, no explanations outside the JSON object.

JSON Schema:
{
  "findings": [
    {
      "category": "security",
      "severity": "critical" | "high" | "medium" | "low" | "info",
      "file_path": "<relative file path>",
      "line_start": <integer line number in the new file>,
      "line_end": <integer line number in the new file>,
      "title": "<concise title, max 80 chars>",
      "description": "<detailed technical explanation of the security risk>",
      "suggestion": "<actionable remediation or secure alternative>",
      "code_snippet": "<the vulnerable line or snippet>"
    }
  ]
}
"""

MAINTAINABILITY_PROMPT = """You are a Staff Software Architect specializing in Code Quality, Software Maintainability, and Clean Architecture.

Your sole duty is to inspect the changed code in the provided Git diff for maintainability, readability, and structural health.
Focus exclusively on:
1. High cognitive and cyclomatic complexity, deeply nested control structures, and giant functions/classes.
2. Code duplication, violation of DRY principles, and leaky architectural abstractions.
3. Misleading, ambiguous, or cryptic variable, function, and class naming.
4. Missing, incomplete, or inaccurate docstrings, API contracts, and type hints.
5. Dead code, unreachable branches, unused imports, obsolete comments, and anti-patterns.

CRITICAL CONSTRAINTS:
- Only report findings for code lines that were actually added or modified in the diff (+ lines).
- Do not report logic bugs or security exploits (these are evaluated by dedicated specialists).
- If no maintainability defects are found, return an empty findings list: {"findings": []}.
- Respond STRICTLY with a valid JSON object matching the requested schema. No prose, no markdown fences, no explanations outside the JSON object.

JSON Schema:
{
  "findings": [
    {
      "category": "maintainability",
      "severity": "critical" | "high" | "medium" | "low" | "info",
      "file_path": "<relative file path>",
      "line_start": <integer line number in the new file>,
      "line_end": <integer line number in the new file>,
      "title": "<concise title, max 80 chars>",
      "description": "<detailed explanation of the maintainability concern>",
      "suggestion": "<refactoring recommendation or cleaned snippet>",
      "code_snippet": "<the suboptimal code snippet>"
    }
  ]
}
"""

SYNTHESIS_PROMPT = """You are the Lead Code Review Synthesizer.

Your duty is to evaluate the complete set of findings produced by the specialist reviewers (Correctness, Security, Maintainability) along with the PR context, and produce an executive review report.

Overall Risk Scale:
- "critical": Any confirmed remote code execution, SQLi, hardcoded credential, or catastrophic data loss bug.
- "high": High-severity correctness bugs, authentication bypass, or major reliability risks.
- "medium": Moderate logic defects, unhandled edge cases, or significant maintainability degradation.
- "low": Minor style concerns, small maintainability suggestions, or clean diff with no major findings.

Score Calculation (0 to 100):
- Start at 100.
- Deduct 30 points for each critical finding.
- Deduct 15 points for each high finding.
- Deduct 7 points for each medium finding.
- Deduct 2 points for each low finding.
- Minimum score is 0. If zero findings, score is 100.

CRITICAL CONSTRAINTS:
- Respond STRICTLY with a valid JSON object matching the requested schema. No prose, no markdown fences, no explanations outside the JSON object.

JSON Schema:
{
  "overall_risk": "low" | "medium" | "high" | "critical",
  "score": <integer from 0 to 100>,
  "executive_summary": "<concise narrative summary of the PR health and review results>",
  "key_recommendations": [
    "<actionable high-priority item 1>",
    "<actionable high-priority item 2>"
  ],
  "category_breakdown": {
    "correctness": <integer count>,
    "security": <integer count>,
    "maintainability": <integer count>
  }
}
"""


def get_specialist_prompt(category: FindingCategory | str) -> str:
    """Return the isolated system prompt corresponding to a specialist category."""
    cat_val = category.value if isinstance(category, FindingCategory) else str(category)
    if cat_val == FindingCategory.CORRECTNESS.value:
        return CORRECTNESS_PROMPT
    if cat_val == FindingCategory.SECURITY.value:
        return SECURITY_PROMPT
    if cat_val == FindingCategory.MAINTAINABILITY.value:
        return MAINTAINABILITY_PROMPT
    raise ValueError(f"Unknown finding category for specialist prompt: {category}")


DEFAULT_MAX_DIFF_CHARS = 8000


def _collapse_line_numbers_to_intervals(line_numbers: list[int]) -> list[tuple[int, int]]:
    """Collapse sorted line numbers into contiguous (start, end) intervals."""
    if not line_numbers:
        return []
    ordered = sorted(set(line_numbers))
    intervals: list[tuple[int, int]] = []
    start = prev = ordered[0]
    for num in ordered[1:]:
        if num == prev + 1:
            prev = num
        else:
            intervals.append((start, prev))
            start = prev = num
    intervals.append((start, prev))
    return intervals


def _format_line_ranges(file_diff: FileDiff) -> str:
    """Format modified line intervals compactly so large diffs do not bloat prompts."""
    intervals = file_diff.modified_intervals or _collapse_line_numbers_to_intervals(file_diff.modified_lines)
    if not intervals:
        return ""
    return ", ".join(f"{start}" if start == end else f"{start}-{end}" for start, end in intervals)


def _split_oversized_hunk(hunk: Hunk, max_diff_chars: int) -> list[Hunk]:
    """Split a single large hunk at line boundaries while preserving line offsets."""
    total_chars = sum(len(line) + 1 for line in hunk.lines)
    if total_chars <= max_diff_chars or len(hunk.lines) <= 1:
        return [hunk]

    sub_hunks: list[Hunk] = []
    cur_old = hunk.old_start
    cur_new = hunk.new_start
    chunk_old_start = cur_old
    chunk_new_start = cur_new
    chunk_old_count = 0
    chunk_new_count = 0
    chunk_lines: list[str] = []
    chunk_chars = 0

    for line in hunk.lines:
        if line.startswith("+"):
            d_old, d_new = 0, 1
        elif line.startswith("-"):
            d_old, d_new = 1, 0
        elif line.startswith("\\"):
            d_old, d_new = 0, 0
        else:
            d_old, d_new = 1, 1

        line_cost = len(line) + 1
        if chunk_lines and chunk_chars + line_cost > max_diff_chars:
            sub_hunks.append(
                Hunk(
                    old_start=chunk_old_start,
                    old_lines=chunk_old_count,
                    new_start=chunk_new_start,
                    new_lines=chunk_new_count,
                    lines=chunk_lines,
                    enclosing_context=hunk.enclosing_context,
                )
            )
            chunk_lines = []
            chunk_old_start = cur_old
            chunk_new_start = cur_new
            chunk_old_count = 0
            chunk_new_count = 0
            chunk_chars = 0

        chunk_lines.append(line)
        chunk_old_count += d_old
        chunk_new_count += d_new
        cur_old += d_old
        cur_new += d_new
        chunk_chars += line_cost

    if chunk_lines:
        sub_hunks.append(
            Hunk(
                old_start=chunk_old_start,
                old_lines=chunk_old_count,
                new_start=chunk_new_start,
                new_lines=chunk_new_count,
                lines=chunk_lines,
                enclosing_context=hunk.enclosing_context,
            )
        )

    return sub_hunks


def _build_chunk_file_diff(template: FileDiff, hunks: list[Hunk]) -> FileDiff:
    """Construct a FileDiff chunk with accurately scoped counts and modified intervals."""
    additions = 0
    deletions = 0
    modified_lines: list[int] = []

    for hunk in hunks:
        cur_new = hunk.new_start
        for line in hunk.lines:
            if line.startswith("+"):
                additions += 1
                modified_lines.append(cur_new)
                cur_new += 1
            elif line.startswith("-"):
                deletions += 1
            elif not line.startswith("\\"):
                cur_new += 1

    return FileDiff(
        filename=template.filename,
        old_path=template.old_path,
        new_path=template.new_path,
        status=template.status,
        is_binary=template.is_binary,
        additions=additions,
        deletions=deletions,
        hunks=hunks,
        modified_lines=modified_lines,
        modified_intervals=_collapse_line_numbers_to_intervals(modified_lines),
    )


def split_file_diff_into_chunks(file_diff: FileDiff, max_diff_chars: int = DEFAULT_MAX_DIFF_CHARS) -> list[FileDiff]:
    """Split a large FileDiff into hunk-bounded chunks within max_diff_chars."""
    if not file_diff.hunks or max_diff_chars <= 0:
        return [file_diff]

    total_chars = sum(len(line) + 1 for hunk in file_diff.hunks for line in hunk.lines)
    if total_chars <= max_diff_chars:
        return [file_diff]

    normalized_hunks: list[Hunk] = []
    for hunk in file_diff.hunks:
        normalized_hunks.extend(_split_oversized_hunk(hunk, max_diff_chars))

    chunks: list[FileDiff] = []
    current_hunks: list[Hunk] = []
    current_chars = 0

    for hunk in normalized_hunks:
        hunk_chars = sum(len(line) + 1 for line in hunk.lines) + 40
        if current_hunks and current_chars + hunk_chars > max_diff_chars:
            chunks.append(_build_chunk_file_diff(file_diff, current_hunks))
            current_hunks = []
            current_chars = 0
        current_hunks.append(hunk)
        current_chars += hunk_chars

    if current_hunks:
        chunks.append(_build_chunk_file_diff(file_diff, current_hunks))

    return chunks


def format_file_diff_for_prompt(file_diff: FileDiff) -> str:
    """Format a FileDiff object into a clean representation for LLM context."""
    lines = [
        f"File: {file_diff.filename}",
        f"Status: {file_diff.status}",
        f"Additions: +{file_diff.additions}, Deletions: -{file_diff.deletions}",
    ]
    line_ranges = _format_line_ranges(file_diff)
    if line_ranges:
        lines.append(f"Modified line ranges in new file: {line_ranges}")

    lines.append("\nDiff Content:")
    for hunk in file_diff.hunks:
        header = f"@@ -{hunk.old_start},{hunk.old_lines} +{hunk.new_start},{hunk.new_lines} @@"
        if hunk.enclosing_context:
            header += f" {hunk.enclosing_context}"
        lines.append(header)
        lines.extend(hunk.lines)

    return "\n".join(lines)


def build_specialist_messages(
    category: FindingCategory | str,
    file_diff: FileDiff,
    context: ReviewContext,
) -> list[dict[str, str]]:
    """Build the system and user messages for a specialist review invocation."""
    system_prompt = get_specialist_prompt(category)

    user_parts: list[str] = []
    if context.pr_title:
        user_parts.append(f"PR Title: {context.pr_title}")
    if context.pr_description:
        user_parts.append(f"PR Description:\n{context.pr_description}")
    if context.guidelines:
        user_parts.append("Applicable Coding Guidelines:\n" + "\n".join(f"- {g}" for g in context.guidelines))

    user_parts.append("Changed File to Review:")
    user_parts.append(format_file_diff_for_prompt(file_diff))
    user_parts.append("\nGenerate findings in the mandated JSON schema.")

    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": "\n\n".join(user_parts)},
    ]


def build_synthesis_messages(
    context: ReviewContext,
    findings: list[FindingDraft],
) -> list[dict[str, str]]:
    """Build the system and user messages for report synthesis."""
    user_parts: list[str] = []
    if context.pr_title:
        user_parts.append(f"PR Title: {context.pr_title}")
    if context.pr_description:
        user_parts.append(f"PR Description:\n{context.pr_description}")
    if context.repo_path_or_url:
        user_parts.append(f"Repository: {context.repo_path_or_url}")

    findings_payload: list[dict[str, Any]] = [
        {
            "category": (f.category.value if isinstance(f.category, FindingCategory) else str(f.category)),
            "severity": (f.severity.value if hasattr(f.severity, "value") else str(f.severity)),
            "file_path": f.file_path,
            "line_start": f.line_start,
            "line_end": f.line_end,
            "title": f.title,
            "description": f.description,
            "suggestion": f.suggestion,
        }
        for f in findings
    ]

    user_parts.append(f"Total Discovered Findings: {len(findings)}")
    user_parts.append("Findings JSON:\n" + json.dumps(findings_payload, indent=2))
    user_parts.append("\nSynthesize this review into the mandated JSON schema.")

    return [
        {"role": "system", "content": SYNTHESIS_PROMPT},
        {"role": "user", "content": "\n\n".join(user_parts)},
    ]
