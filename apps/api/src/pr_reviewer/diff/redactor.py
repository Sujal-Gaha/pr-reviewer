"""Secret redaction engine for scrubbing sensitive credentials from diffs."""

import re

REDACTION_MARKER = "[REDACTED_SECRET]"

# Compiled regex patterns for well-known credentials
_PRIVATE_KEY_BLOCK_PATTERN = re.compile(
    r"-----BEGIN (?:[A-Z0-9_-]+ )?PRIVATE KEY-----[\s\S]*?-----END (?:[A-Z0-9_-]+ )?PRIVATE KEY-----"
)
_PRIVATE_KEY_LINE_PATTERN = re.compile(
    r"-----(?:BEGIN|END) (?:[A-Z0-9_-]+ )?PRIVATE KEY-----"
)

_AWS_ACCESS_KEY_PATTERN = re.compile(r"\b(AKIA[0-9A-Z]{16})\b")
_GOOGLE_API_KEY_PATTERN = re.compile(r"\b(AIza[0-9A-Za-z\-_]{35,40})\b")
_GITHUB_PAT_PATTERN = re.compile(
    r"\b(gh[pousr]_[A-Za-z0-9_]{36,255}|github_pat_[A-Za-z0-9_]{50,150})\b"
)
_GITLAB_PAT_PATTERN = re.compile(r"\b(glpat-[A-Za-z0-9\-_]{20,})\b")
_SLACK_TOKEN_PATTERN = re.compile(r"\b(xox[baprs]-[0-9a-zA-Z]{10,48})\b")
_BEARER_TOKEN_PATTERN = re.compile(r"(?i)\b(Bearer\s+)([A-Za-z0-9_\-\.]{20,})\b")
_DB_URI_PASSWORD_PATTERN = re.compile(
    r"([a-zA-Z][a-zA-Z0-9+.-]*://[^:\s/]+:)([^@\s/]+)(@)"
)

# Quoted assignment pattern: key = "secret" or "key": "secret"
_QUOTED_ASSIGNMENT_PATTERN = re.compile(
    r"""(?i)(["']?(?:api[_-]?key|apikey|secret[_-]?key|secret|password|passwd|auth[_-]?token|access[_-]?token|client[_-]?secret|private[_-]?key)["']?\s*[:=]\s*["'])([^"'\r\n]+)(["'])"""
)

# Unquoted YAML/ENV assignment pattern: KEY=secret or key: secret (strictly non-quoted)
_UNQUOTED_ASSIGNMENT_PATTERN = re.compile(
    r"""(?i)(^[ \t\+\-]*\b(?:api[_-]?key|apikey|secret[_-]?key|secret|password|passwd|auth[_-]?token|access[_-]?token|client[_-]?secret)\b\s*[:=]\s*)([^"'\s#\r\n]{8,})""",
    re.MULTILINE,
)


def redact_secrets(text: str) -> tuple[str, bool]:
    """Scrub sensitive credentials, tokens, private keys, and passwords from text.

    Preserves surrounding syntax, whitespace, and indentation.
    Returns (sanitized_text, has_redacted).
    """
    if not text:
        return text, False

    original = text
    redacted = text

    # 1. Private key blocks (RSA, OpenSSH, PGP, etc.) and standalone markers
    redacted = _PRIVATE_KEY_BLOCK_PATTERN.sub(REDACTION_MARKER, redacted)
    redacted = _PRIVATE_KEY_LINE_PATTERN.sub(REDACTION_MARKER, redacted)

    # 2. Cloud and service-specific tokens
    redacted = _AWS_ACCESS_KEY_PATTERN.sub(REDACTION_MARKER, redacted)
    redacted = _GOOGLE_API_KEY_PATTERN.sub(REDACTION_MARKER, redacted)
    redacted = _GITHUB_PAT_PATTERN.sub(REDACTION_MARKER, redacted)
    redacted = _GITLAB_PAT_PATTERN.sub(REDACTION_MARKER, redacted)
    redacted = _SLACK_TOKEN_PATTERN.sub(REDACTION_MARKER, redacted)

    # 3. Bearer tokens: Bearer <token>
    def _replace_bearer(match: re.Match[str]) -> str:
        prefix = match.group(1)
        token = match.group(2)
        if token == REDACTION_MARKER:
            return match.group(0)
        return f"{prefix}{REDACTION_MARKER}"

    redacted = _BEARER_TOKEN_PATTERN.sub(_replace_bearer, redacted)

    # 4. Database URI passwords: postgresql://user:pass@host
    def _replace_db_uri(match: re.Match[str]) -> str:
        scheme_user = match.group(1)
        password = match.group(2)
        at = match.group(3)
        if password == REDACTION_MARKER:
            return match.group(0)
        return f"{scheme_user}{REDACTION_MARKER}{at}"

    redacted = _DB_URI_PASSWORD_PATTERN.sub(_replace_db_uri, redacted)

    # 5. Quoted assignments: api_key = "..."
    def _replace_quoted_assignment(match: re.Match[str]) -> str:
        prefix = match.group(1)
        val = match.group(2)
        suffix = match.group(3)
        if val == REDACTION_MARKER or len(val.strip()) < 4:
            return match.group(0)
        return f"{prefix}{REDACTION_MARKER}{suffix}"

    redacted = _QUOTED_ASSIGNMENT_PATTERN.sub(_replace_quoted_assignment, redacted)

    # 6. Unquoted assignments in configs / env files: API_KEY=abc12345
    def _replace_unquoted_assignment(match: re.Match[str]) -> str:
        prefix = match.group(1)
        val = match.group(2)
        if REDACTION_MARKER in val:
            return match.group(0)

        # Ignore code expressions containing punctuation, brackets, member access, or calls
        if any(
            char in val for char in ("(", ")", "[", "]", ".", ",", ";", "{", "}", "$")
        ):
            return match.group(0)

        # Ignore common language literal identifiers
        val_clean = val.lower().strip()
        if val_clean in ("none", "null", "true", "false", "undefined", "default"):
            return match.group(0)

        return f"{prefix}{REDACTION_MARKER}"

    redacted = _UNQUOTED_ASSIGNMENT_PATTERN.sub(_replace_unquoted_assignment, redacted)

    has_redacted = redacted != original
    return redacted, has_redacted


def redact_diff_lines(lines: list[str]) -> tuple[list[str], bool]:
    """Redact secrets specifically from diff lines, scrubbing added/modified lines.

    Preserves diff markers ('+', '-', ' ') and syntax.
    Returns (sanitized_lines, has_redacted).
    """
    joined = "\n".join(lines)
    sanitized, has_redacted = redact_secrets(joined)
    return sanitized.split("\n"), has_redacted
