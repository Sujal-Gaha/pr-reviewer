"""Tests for unified diff parser, exact line mapping, hunk parsing, and recovery."""

from pathlib import Path

from pr_reviewer.diff.parser import (
    UnifiedDiffParser,
    extract_enclosing_context,
    parse_diff,
)
from pr_reviewer.diff.redactor import REDACTION_MARKER


def _read_fixture(filename: str) -> str:
    path = Path(__file__).parent / "fixtures" / filename
    return path.read_text(encoding="utf-8")


def test_clean_diff_parsing() -> None:
    diff_text = _read_fixture("clean.diff")
    result = parse_diff(diff_text)

    assert result.is_empty is False
    assert result.is_binary_only is False
    assert result.diff_summary.total_files == 2
    assert result.diff_summary.total_additions == 11
    assert result.diff_summary.total_deletions == 1
    assert result.diff_summary.has_secrets_redacted is False
    assert result.diff_summary.has_binaries is False

    # Check src/calculator.py
    calc = next(f for f in result.files if f.filename == "src/calculator.py")
    assert calc.status == "modified"
    assert calc.additions == 3
    assert calc.deletions == 1
    assert len(calc.hunks) == 1
    assert (
        calc.hunks[0].enclosing_context
        == "def calculate_total(items: list[dict]) -> float:"
    )
    # In clean.diff: lines 15,16 are context, 17 was deletion replaced by 3 additions (17, 18, 19)
    assert calc.modified_lines == [17, 18, 19]
    assert calc.modified_intervals == [(17, 19)]
    assert calc.is_line_modified(18) is True
    assert calc.is_line_modified(10) is False

    # Check src/user.ts
    user = next(f for f in result.files if f.filename == "src/user.ts")
    assert user.status == "added"
    assert user.additions == 8
    assert user.deletions == 0
    assert user.modified_lines == list(range(1, 9))
    assert user.modified_intervals == [(1, 8)]


def test_enclosing_scope_extracted() -> None:
    h1 = "@@ -40,6 +40,8 @@ def process_payment(order_id: str):"
    assert extract_enclosing_context(h1) == "def process_payment(order_id: str):"

    h2 = "@@ -10,3 +10,5 @@ class AccountService:"
    assert extract_enclosing_context(h2) == "class AccountService:"

    h3 = "@@ -1,5 +1,5 @@"
    assert extract_enclosing_context(h3) is None

    h4 = "@@ -15,2 +15,4 @@   async function authenticate()   "
    assert extract_enclosing_context(h4) == "async function authenticate()"


def test_exact_line_mapping() -> None:
    diff_text = """diff --git a/app.py b/app.py
--- a/app.py
+++ b/app.py
@@ -10,6 +10,8 @@ def run():
     init()
-    old_call()
+    first_new()
+    second_new()
     finish()
-    cleanup()
+    third_new()
"""
    result = parse_diff(diff_text)
    assert len(result.files) == 1
    file_diff = result.files[0]

    # Trace:
    # 10:  init() -> old 10, new 10
    # -old_call() -> old 11
    # +first_new() -> new 11
    # +second_new() -> new 12
    #  finish() -> old 12, new 13
    # -cleanup() -> old 13
    # +third_new() -> new 14
    assert file_diff.modified_lines == [11, 12, 14]
    assert file_diff.modified_intervals == [(11, 12), (14, 14)]
    assert file_diff.is_line_modified(11) is True
    assert file_diff.is_line_modified(12) is True
    assert file_diff.is_line_modified(13) is False
    assert file_diff.is_line_modified(14) is True
    assert file_diff.additions == 3
    assert file_diff.deletions == 2


def test_malformed_diff_recovery() -> None:
    diff_text = _read_fixture("malformed_hunks.diff")
    # Must not raise an exception
    result = parse_diff(diff_text)

    assert result.is_empty is False
    assert len(result.files) == 1
    file_diff = result.files[0]
    assert file_diff.filename == "src/corrupt.py"

    # Both hunks should be present (the corrupt one recovered safely + valid second hunk)
    assert len(file_diff.hunks) == 2
    # Second hunk should have valid enclosing context
    assert file_diff.hunks[1].enclosing_context == "def valid_func():"
    assert file_diff.additions > 0


def test_empty_diff() -> None:
    diff_text = _read_fixture("empty.diff")
    result = parse_diff(diff_text)

    assert result.is_empty is True
    assert result.is_binary_only is False
    assert len(result.files) == 0
    assert result.diff_summary.total_files == 0

    # Whitespace only
    result_ws = parse_diff("   \n\n\t  ")
    assert result_ws.is_empty is True
    assert len(result_ws.files) == 0


def test_binary_only_diff() -> None:
    diff_text = _read_fixture("binary_only.diff")
    result = parse_diff(diff_text)

    assert result.is_empty is False
    assert result.is_binary_only is True
    assert result.diff_summary.has_binaries is True
    assert len(result.files) == 2
    assert all(f.is_binary for f in result.files)
    assert all(len(f.hunks) == 0 for f in result.files)


def test_security_leak_diff_redacted() -> None:
    diff_text = _read_fixture("security_leak.diff")
    result = parse_diff(diff_text, redact=True)

    assert result.diff_summary.has_secrets_redacted is True
    file_diff = result.files[0]
    all_lines = "".join(line for h in file_diff.hunks for line in h.lines)
    assert REDACTION_MARKER in all_lines
    assert "AKIAIOSFODNN7EXAMPLE" not in all_lines
    assert "supersecret_password_12345" not in all_lines
    assert "ghp_1234567890abcdefghijklmnopqrstuvwxyz" not in all_lines
    # Forensic check: ensure intermediate private key payload is thoroughly scrubbed
    assert "MIIEow" not in all_lines
    assert "BEGIN RSA PRIVATE KEY" not in all_lines


def test_multi_hunk_additions_and_pure_deletions() -> None:
    diff_text = """diff --git a/multi.py b/multi.py
--- a/multi.py
+++ b/multi.py
@@ -10,3 +10,5 @@ def first():
     a = 1
+    b = 2
+    c = 3
     return a
@@ -80,4 +82,0 @@ def second():
-    deprecated_one()
-    deprecated_two()
-    deprecated_three()
-    deprecated_four()
"""
    result = parse_diff(diff_text)
    assert len(result.files) == 1
    file_diff = result.files[0]
    assert len(file_diff.hunks) == 2
    # Hunk 1 additions
    assert 11 in file_diff.modified_lines
    assert 12 in file_diff.modified_lines
    # Pure deletion hunk anchor (line 82) must be preserved in intervals
    assert file_diff.is_line_modified(11) is True
    assert file_diff.is_line_modified(82) is True
    assert (82, 82) in file_diff.modified_intervals
    assert (11, 12) in file_diff.modified_intervals


def test_quoted_git_paths_with_spaces() -> None:
    diff_text = """diff --git "a/deep directory/spaced file.py" "b/deep directory/spaced file.py"
index 1234567..89abcdef 100644
--- "a/deep directory/spaced file.py"
+++ "b/deep directory/spaced file.py"
@@ -1,2 +1,3 @@
 def run():
+    print("ok")
"""
    result = parse_diff(diff_text)
    assert len(result.files) == 1
    file_diff = result.files[0]
    assert file_diff.filename == "deep directory/spaced file.py"
    assert file_diff.old_path == "deep directory/spaced file.py"
    assert file_diff.new_path == "deep directory/spaced file.py"
    assert file_diff.additions == 1


def test_deleted_secret_line_redacted() -> None:
    diff_text = """diff --git a/cleanup.py b/cleanup.py
--- a/cleanup.py
+++ b/cleanup.py
@@ -1,3 +1,3 @@
 def auth():
-    api_key = "AKIAIOSFODNN7EXAMPLE"
+    api_key = os.environ["API_KEY"]
"""
    result = parse_diff(diff_text, redact=True)
    assert result.diff_summary.has_secrets_redacted is True
    file_diff = result.files[0]
    hunk_text = "".join(line for h in file_diff.hunks for line in h.lines)
    assert "AKIAIOSFODNN7EXAMPLE" not in hunk_text
    assert REDACTION_MARKER in hunk_text
    # Benign replacement must NOT be redacted
    assert 'api_key = os.environ["API_KEY"]' in hunk_text


def test_added_and_deleted_file_path_semantics() -> None:
    diff_text = """diff --git a/new_file.py b/new_file.py
new file mode 100644
--- /dev/null
+++ b/new_file.py
@@ -0,0 +1,2 @@
+def new_func():
+    pass
diff --git a/deleted_file.py b/deleted_file.py
deleted file mode 100644
--- a/deleted_file.py
+++ /dev/null
@@ -1,2 +0,0 @@
-def old_func():
-    pass
"""
    result = parse_diff(diff_text)
    assert len(result.files) == 2
    added = next(f for f in result.files if f.filename == "new_file.py")
    deleted = next(f for f in result.files if f.filename == "deleted_file.py")

    assert added.status == "added"
    assert added.old_path is None
    assert added.new_path == "new_file.py"

    assert deleted.status == "deleted"
    assert deleted.old_path == "deleted_file.py"
    assert deleted.new_path is None


def test_security_leak_without_redaction() -> None:
    diff_text = _read_fixture("security_leak.diff")
    result = parse_diff(diff_text, redact=False)

    assert result.diff_summary.has_secrets_redacted is False
    file_diff = result.files[0]
    all_lines = "".join(line for h in file_diff.hunks for line in h.lines)
    assert "AKIAIOSFODNN7EXAMPLE" in all_lines


def test_pure_deletion_hunk_interval() -> None:
    diff_text = """diff --git a/del.py b/del.py
--- a/del.py
+++ b/del.py
@@ -10,3 +10,0 @@
-line1
-line2
-line3
"""
    result = parse_diff(diff_text)
    assert len(result.files) == 1
    file_diff = result.files[0]
    assert file_diff.deletions == 3
    assert file_diff.additions == 0
    assert file_diff.modified_lines == []
    # Deletion anchor should be preserved in intervals
    assert file_diff.modified_intervals == [(10, 10)]
    assert file_diff.is_line_modified(10) is True


def test_renamed_file_detection() -> None:
    diff_text = """diff --git a/old_name.py b/new_name.py
similarity index 100%
rename from old_name.py
rename to new_name.py
"""
    result = parse_diff(diff_text)
    assert len(result.files) == 1
    file_diff = result.files[0]
    assert file_diff.status == "renamed"
    assert file_diff.filename == "new_name.py"
    assert file_diff.old_path == "old_name.py"
    assert file_diff.new_path == "new_name.py"


def test_unified_diff_parser_class_instance() -> None:
    parser = UnifiedDiffParser(max_size_kb=500, redact=True)
    res = parser.parse("")
    assert res.is_empty is True


def test_deleted_unindented_private_key_redacted() -> None:
    diff_text = """diff --git a/key.pem b/key.pem
deleted file mode 100644
--- a/key.pem
+++ /dev/null
@@ -1,4 +0,0 @@
------BEGIN OPENSSH PRIVATE KEY-----
-b3BlbnNzaC1rZXktdjEAAAAABG5vbmUAAAAEbm9uZQAAAAAAAAABAAABlwAAAAdzc2gtcn
-NhAAAAAwEAAQAAAYEAv9X6zY7F6Yw=
------END OPENSSH PRIVATE KEY-----
"""
    result = parse_diff(diff_text, redact=True)
    assert result.diff_summary.has_secrets_redacted is True
    assert len(result.files) == 1
    file_diff = result.files[0]
    all_lines = "".join(line for h in file_diff.hunks for line in h.lines)
    assert "b3BlbnNzaC" not in all_lines
    assert "BEGIN OPENSSH PRIVATE KEY" not in all_lines
    assert REDACTION_MARKER in all_lines


def test_patch_without_mode_headers_added_and_deleted() -> None:
    # Diff without 'new file mode' or 'deleted file mode'
    diff_text = """diff --git a/new_patch.py b/new_patch.py
--- /dev/null
+++ b/new_patch.py
@@ -0,0 +1,1 @@
+print("added without mode")
diff --git a/old_patch.py b/old_patch.py
--- a/old_patch.py
+++ /dev/null
@@ -1,1 +0,0 @@
-print("deleted without mode")
"""
    result = parse_diff(diff_text)
    assert len(result.files) == 2
    added = next(f for f in result.files if f.filename == "new_patch.py")
    deleted = next(f for f in result.files if f.filename == "old_patch.py")

    assert added.status == "added"
    assert added.old_path is None
    assert added.new_path == "new_patch.py"

    assert deleted.status == "deleted"
    assert deleted.old_path == "old_patch.py"
    assert deleted.new_path is None


def test_subpath_in_top_level_directory_named_a() -> None:
    diff_text = """diff --git a/a/main.py b/a/main.py
index 1234567..89abcdef 100644
--- a/a/main.py
+++ b/a/main.py
@@ -1,1 +1,2 @@
 def main():
+    pass
"""
    result = parse_diff(diff_text)
    assert len(result.files) == 1
    file_diff = result.files[0]
    assert file_diff.filename == "a/main.py"
    assert file_diff.old_path == "a/main.py"
    assert file_diff.new_path == "a/main.py"


def test_added_increment_expression_tracked() -> None:
    diff_text = """diff --git a/counter.cpp b/counter.cpp
--- a/counter.cpp
+++ b/counter.cpp
@@ -1,1 +1,2 @@
 void step() {
+++counter;
"""
    result = parse_diff(diff_text)
    assert len(result.files) == 1
    file_diff = result.files[0]
    assert file_diff.additions == 1
    assert file_diff.modified_lines == [2]
    assert file_diff.is_line_modified(2) is True
