"""Filters for detecting and ignoring binary files, lockfiles, and oversized diffs."""

from pathlib import PurePath

from pr_reviewer.errors import InvalidDiffError

# Standard binary file extensions
BINARY_EXTENSIONS: frozenset[str] = frozenset(
    {
        # Images
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".ico",
        ".bmp",
        ".webp",
        ".avif",
        ".tiff",
        # Compiled / bytecode / libraries
        ".wasm",
        ".pyc",
        ".pyo",
        ".pyd",
        ".so",
        ".dylib",
        ".dll",
        ".exe",
        ".bin",
        ".o",
        ".a",
        ".lib",
        ".class",
        ".jar",
        # Archives
        ".zip",
        ".tar",
        ".gz",
        ".tgz",
        ".bz2",
        ".xz",
        ".7z",
        ".rar",
        # Fonts
        ".woff",
        ".woff2",
        ".ttf",
        ".eot",
        ".otf",
        # Media & Documents
        ".mp3",
        ".mp4",
        ".mov",
        ".avi",
        ".wav",
        ".pdf",
    }
)

# Lockfiles that should be ignored during code reviews
LOCKFILE_NAMES: frozenset[str] = frozenset(
    {
        "pnpm-lock.yaml",
        "package-lock.json",
        "yarn.lock",
        "uv.lock",
        "poetry.lock",
        "pipfile.lock",
        "gemfile.lock",
        "cargo.lock",
        "composer.lock",
        "go.sum",
        "flake.lock",
    }
)

# Suffixes for minified bundles and source maps
MINIFIED_SUFFIXES: tuple[str, ...] = (
    ".min.js",
    ".min.css",
    ".min.mjs",
    ".min.cjs",
    ".bundle.js",
    ".bundle.css",
    ".js.map",
    ".css.map",
)


def is_binary_path(file_path: str) -> bool:
    """Check if a file path corresponds to a known binary file extension."""
    if not file_path:
        return False
    path = PurePath(file_path)
    return path.suffix.lower() in BINARY_EXTENSIONS


def is_lockfile_or_minified(file_path: str) -> bool:
    """Check if a file is a dependency lockfile, generated bundle, or sourcemap."""
    if not file_path:
        return False
    path = PurePath(file_path)
    name = path.name.lower()

    if name in LOCKFILE_NAMES:
        return True

    return any(name.endswith(suffix) for suffix in MINIFIED_SUFFIXES)


def should_ignore_file(file_path: str) -> bool:
    """Determine whether a file should be completely omitted from code review.

    Excludes lockfiles, minified files, but binaries are typically tracked with is_binary=True.
    """
    return is_lockfile_or_minified(file_path)


def validate_diff_size(diff_content: str | bytes, max_size_kb: int = 1024) -> None:
    """Verify that diff size does not exceed the allowed threshold.

    Raises InvalidDiffError if diff exceeds max_size_kb.
    """
    size_bytes = (
        len(diff_content.encode("utf-8"))
        if isinstance(diff_content, str)
        else len(diff_content)
    )

    size_kb = size_bytes / 1024.0
    if size_kb > max_size_kb:
        raise InvalidDiffError(
            f"Diff size ({size_kb:.1f} KB) exceeds maximum allowed limit of {max_size_kb} KB"
        )
