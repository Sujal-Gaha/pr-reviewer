"""Tests for diff filters: binary detection, lockfile exclusion, and diff size validation."""

from pathlib import Path

import pytest

from pr_reviewer.diff.filters import (
    is_binary_path,
    is_lockfile_or_minified,
    should_ignore_file,
    validate_diff_size,
)
from pr_reviewer.diff.parser import parse_diff
from pr_reviewer.errors import InvalidDiffError


def test_is_binary_path() -> None:
    assert is_binary_path("logo.png") is True
    assert is_binary_path("images/hero.webp") is True
    assert is_binary_path("lib/module.wasm") is True
    assert is_binary_path("bin/app.exe") is True
    assert is_binary_path("cache/test.pyc") is True
    assert is_binary_path("doc.pdf") is True

    assert is_binary_path("main.py") is False
    assert is_binary_path("App.tsx") is False
    assert is_binary_path("README.md") is False
    assert is_binary_path("") is False


def test_is_lockfile_or_minified() -> None:
    assert is_lockfile_or_minified("pnpm-lock.yaml") is True
    assert is_lockfile_or_minified("package-lock.json") is True
    assert is_lockfile_or_minified("uv.lock") is True
    assert is_lockfile_or_minified("poetry.lock") is True
    assert is_lockfile_or_minified("Cargo.lock") is True
    assert is_lockfile_or_minified("vendor/bundle/app.min.js") is True
    assert is_lockfile_or_minified("styles/main.min.css") is True
    assert is_lockfile_or_minified("dist/vendor.bundle.js") is True
    assert is_lockfile_or_minified("dist/main.js.map") is True

    assert is_lockfile_or_minified("package.json") is False
    assert is_lockfile_or_minified("pyproject.toml") is False
    assert is_lockfile_or_minified("main.js") is False
    assert is_lockfile_or_minified("") is False


def test_should_ignore_file() -> None:
    assert should_ignore_file("pnpm-lock.yaml") is True
    assert should_ignore_file("app.min.js") is True
    assert should_ignore_file("src/index.ts") is False


def test_validate_diff_size_within_limit() -> None:
    small_diff = "diff --git a/a.py b/a.py\n+print('hello')\n"
    # Should not raise
    validate_diff_size(small_diff, max_size_kb=10)


def test_validate_diff_size_exceeds_limit() -> None:
    oversized_content = "x" * (1024 * 100 + 1)  # ~100 KB
    with pytest.raises(InvalidDiffError) as exc_info:
        validate_diff_size(oversized_content, max_size_kb=50)

    assert "exceeds maximum allowed limit" in str(exc_info.value)
    assert exc_info.value.code == "invalid_diff"
    assert exc_info.value.status_code == 422


def test_parse_diff_rejects_oversized_fixture() -> None:
    fixture_path = Path(__file__).parent / "fixtures" / "oversized.diff"
    content = fixture_path.read_text(encoding="utf-8")

    # Default limit is 1024 KB, oversized fixture is ~1.8 MB
    with pytest.raises(InvalidDiffError) as exc_info:
        parse_diff(content, max_size_kb=1024)

    assert "exceeds maximum allowed limit of 1024 KB" in str(exc_info.value)


def test_lockfiles_are_excluded_from_parsed_diff() -> None:
    diff_with_lockfile = """diff --git a/pnpm-lock.yaml b/pnpm-lock.yaml
index 1234567..89abcdef 100644
--- a/pnpm-lock.yaml
+++ b/pnpm-lock.yaml
@@ -1,3 +1,4 @@
+lockfile content changed
diff --git a/src/app.py b/src/app.py
index a1b2c3d..e4f5a6b 100644
--- a/src/app.py
+++ b/src/app.py
@@ -1,2 +1,3 @@
 def run():
+    print("ok")
"""
    result = parse_diff(diff_with_lockfile)
    assert len(result.files) == 1
    assert result.files[0].filename == "src/app.py"
    assert result.diff_summary.total_files == 1
