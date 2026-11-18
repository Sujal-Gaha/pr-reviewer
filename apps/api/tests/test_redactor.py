"""Tests for secret redaction engine and credential scrubbing."""

from pathlib import Path

from pr_reviewer.diff.redactor import (
    REDACTION_MARKER,
    redact_diff_lines,
    redact_secrets,
)


def test_redact_aws_access_key() -> None:
    raw = '    aws_key = "AKIAIOSFODNN7EXAMPLE"'
    sanitized, redacted = redact_secrets(raw)

    assert redacted is True
    assert REDACTION_MARKER in sanitized
    assert "AKIAIOSFODNN7EXAMPLE" not in sanitized
    assert sanitized.startswith('    aws_key = "')
    assert sanitized.endswith('"')


def test_redact_github_and_gitlab_tokens() -> None:
    raw_ghp = "const token = 'ghp_1234567890abcdefghijklmnopqrstuvwxyz';"
    sanitized_ghp, redacted_ghp = redact_secrets(raw_ghp)
    assert redacted_ghp is True
    assert "ghp_" not in sanitized_ghp
    assert REDACTION_MARKER in sanitized_ghp

    raw_pat = "github_pat_11AAAAAAA01234567890_abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ1234567890"
    sanitized_pat, redacted_pat = redact_secrets(raw_pat)
    assert redacted_pat is True
    assert REDACTION_MARKER in sanitized_pat

    raw_gl = "glpat-abcdef1234567890_xyz"
    sanitized_gl, redacted_gl = redact_secrets(raw_gl)
    assert redacted_gl is True
    assert "glpat-" not in sanitized_gl
    assert REDACTION_MARKER in sanitized_gl


def test_redact_google_and_slack_tokens() -> None:
    raw_google = 'export const API_KEY = "AIzaSyD-1234567890abcdefghijklmnopqrstuv";'
    sanitized_google, redacted_google = redact_secrets(raw_google)
    assert redacted_google is True
    assert "AIza" not in sanitized_google
    assert REDACTION_MARKER in sanitized_google

    # Standalone token (39 chars total, AIza + 35) without quotes
    standalone_google = "connect(AIzaSyD-1234567890abcdefghijklmnopqrstuv)"
    sanitized_standalone, redacted_standalone = redact_secrets(standalone_google)
    assert redacted_standalone is True
    assert "AIza" not in sanitized_standalone
    assert REDACTION_MARKER in sanitized_standalone

    raw_slack = 'slack_token = "xoxb-1234567890-1234567890123-abcdefghijklmnopqrstuvwx"'
    sanitized_slack, redacted_slack = redact_secrets(raw_slack)
    assert redacted_slack is True
    assert "xoxb-" not in sanitized_slack
    assert REDACTION_MARKER in sanitized_slack


def test_redact_bearer_token() -> None:
    raw = "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.e30.t-ID"
    sanitized, redacted = redact_secrets(raw)
    assert redacted is True
    assert sanitized == f"Authorization: Bearer {REDACTION_MARKER}"


def test_redact_database_uri_password() -> None:
    raw = 'db_url = "postgresql://postgres:mySuperSecretPassword@localhost:5432/mydb"'
    sanitized, redacted = redact_secrets(raw)
    assert redacted is True
    assert "mySuperSecretPassword" not in sanitized
    assert f"postgresql://postgres:{REDACTION_MARKER}@localhost:5432/mydb" in sanitized


def test_redact_private_key_block() -> None:
    raw = """+def get_key():
+    return \"\"\"-----BEGIN RSA PRIVATE KEY-----
+MIIEowIBAAKCAQEA0Y3r1234567890abcdef
+-----END RSA PRIVATE KEY-----\"\"\""""

    sanitized, redacted = redact_secrets(raw)
    assert redacted is True
    assert "MIIEow" not in sanitized
    assert "BEGIN RSA PRIVATE KEY" not in sanitized
    assert REDACTION_MARKER in sanitized


def test_preserve_indentation_and_diff_prefix() -> None:
    line = '+        apiKey = "secret12345678"'
    sanitized, redacted = redact_secrets(line)
    assert redacted is True
    assert sanitized == f'+        apiKey = "{REDACTION_MARKER}"'


def test_clean_code_not_modified() -> None:
    code = """def add(a: int, b: int) -> int:
    # Basic addition
    return a + b
"""
    sanitized, redacted = redact_secrets(code)
    assert redacted is False
    assert sanitized == code


def test_no_double_redaction() -> None:
    already_redacted = f'+    token = "{REDACTION_MARKER}"'
    sanitized, redacted = redact_secrets(already_redacted)
    assert redacted is False
    assert sanitized == already_redacted


def test_benign_code_assignments_not_redacted() -> None:
    benign_lines = [
        'api_key = os.environ["MY_KEY"]',
        "password = settings.db_password",
        "token = get_token_from_vault()",
        "api_key = request.headers.get('x-api-key')",
        "password = None",
        "secret = undefined",
        "token = false",
        "api_key = process.env.API_KEY",
    ]
    for line in benign_lines:
        sanitized, had_redaction = redact_secrets(line)
        assert had_redaction is False, f"False positive on benign line: {line}"
        assert sanitized == line


def test_unquoted_env_and_yaml_secrets_redacted() -> None:
    env_line = "API_KEY=my_raw_unquoted_secret_key_12345"
    sanitized_env, redacted_env = redact_secrets(env_line)
    assert redacted_env is True
    assert sanitized_env == f"API_KEY={REDACTION_MARKER}"

    yaml_line = "  password: my_top_secret_plain_yaml_pw"
    sanitized_yaml, redacted_yaml = redact_secrets(yaml_line)
    assert redacted_yaml is True
    assert sanitized_yaml == f"  password: {REDACTION_MARKER}"


def test_security_leak_fixture_scrubbed() -> None:
    fixture_path = Path(__file__).parent / "fixtures" / "security_leak.diff"
    content = fixture_path.read_text(encoding="utf-8")

    sanitized, redacted = redact_secrets(content)
    assert redacted is True
    assert "AKIAIOSFODNN7EXAMPLE" not in sanitized
    assert "supersecret_password_12345" not in sanitized
    assert "ghp_1234567890abcdefghijklmnopqrstuvwxyz" not in sanitized
    assert "super_secret_pw" not in sanitized
    assert "BEGIN RSA PRIVATE KEY" not in sanitized
    assert REDACTION_MARKER in sanitized


def test_redact_diff_lines() -> None:
    lines = [
        "--- a/config.py",
        "+++ b/config.py",
        "@@ -1,3 +1,4 @@",
        " def setup():",
        '+    key = "AKIA1234567890ABCDEF"',
        "     return key",
    ]
    sanitized_lines, had_secrets = redact_diff_lines(lines)
    assert had_secrets is True
    assert f'+    key = "{REDACTION_MARKER}"' in sanitized_lines
