"""Isolated specialist and synthesis prompts for LLM code reviewers."""

import json
from typing import Any

from pr_reviewer.diff.schemas import FileDiff, ReviewContext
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


def format_file_diff_for_prompt(file_diff: FileDiff) -> str:
    """Format a FileDiff object into a clean representation for LLM context."""
    lines = [
        f"File: {file_diff.filename}",
        f"Status: {file_diff.status}",
        f"Additions: +{file_diff.additions}, Deletions: -{file_diff.deletions}",
    ]
    if file_diff.modified_lines:
        lines.append(f"Modified line numbers in new file: {file_diff.modified_lines}")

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
            "category": f.category.value if isinstance(f.category, FindingCategory) else str(f.category),
            "severity": f.severity.value if hasattr(f.severity, "value") else str(f.severity),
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
