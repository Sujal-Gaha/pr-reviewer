-- Enforce referential integrity on every connection: PRAGMA foreign_keys = ON;

-- Repositories tracked
CREATE TABLE IF NOT EXISTS repositories (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    vcs_type TEXT NOT NULL DEFAULT 'git',
    path_or_url TEXT NOT NULL,
    created_at TEXT NOT NULL
);

-- Review Sessions
CREATE TABLE IF NOT EXISTS reviews (
    id TEXT PRIMARY KEY,
    repository_id TEXT REFERENCES repositories(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    source_type TEXT NOT NULL CHECK(source_type IN ('local_diff', 'git_range', 'github_pr')),
    status TEXT NOT NULL CHECK(status IN ('pending', 'analyzing', 'awaiting_approval', 'completed', 'failed')),
    raw_diff_hash TEXT NOT NULL,
    summary_markdown TEXT,
    risk_score TEXT,
    summary_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Changed Files per Review
CREATE TABLE IF NOT EXISTS review_files (
    id TEXT PRIMARY KEY,
    review_id TEXT NOT NULL REFERENCES reviews(id) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('added', 'modified', 'deleted')),
    additions INTEGER NOT NULL DEFAULT 0,
    deletions INTEGER NOT NULL DEFAULT 0,
    patch_summary TEXT
);

-- Structured Review Findings
CREATE TABLE IF NOT EXISTS findings (
    id TEXT PRIMARY KEY,
    review_id TEXT NOT NULL REFERENCES reviews(id) ON DELETE CASCADE,
    file_id TEXT REFERENCES review_files(id) ON DELETE CASCADE,
    category TEXT NOT NULL CHECK(category IN ('correctness', 'security', 'maintainability')),
    severity TEXT NOT NULL CHECK(severity IN ('critical', 'high', 'medium', 'low', 'info')),
    file_path TEXT NOT NULL,
    line_start INTEGER NOT NULL,
    line_end INTEGER NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    suggestion TEXT,
    code_snippet TEXT,
    corroborated_by_tool TEXT,
    status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open', 'accepted', 'dismissed')),
    dedupe_fingerprint TEXT NOT NULL,
    created_at TEXT NOT NULL
);

-- Coding Guidelines (Metadata; Vectors in ChromaDB)
CREATE TABLE IF NOT EXISTS guidelines (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    category TEXT NOT NULL,
    content TEXT NOT NULL,
    chunk_count INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

-- Indices for rapid UI lookups and relational joins
CREATE INDEX IF NOT EXISTS idx_reviews_repo_id ON reviews(repository_id);
CREATE INDEX IF NOT EXISTS idx_review_files_review_id ON review_files(review_id);
CREATE INDEX IF NOT EXISTS idx_findings_review_id ON findings(review_id);
CREATE INDEX IF NOT EXISTS idx_findings_file_id ON findings(file_id);
