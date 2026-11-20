#!/usr/bin/env bash
set -euo pipefail

echo "========================================================================"
echo "AI Pull Request Reviewer - Clean Clone Verification Gate"
echo "========================================================================"

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TEMP_DIR="$(mktemp -d -t pr-reviewer-clean-XXXXXX)"

cleanup() {
    echo "==> Cleaning up temporary directory: ${TEMP_DIR}"
    rm -rf "${TEMP_DIR}"
}
trap cleanup EXIT

echo "==> 1. Cloning local HEAD into fresh directory: ${TEMP_DIR}"
git clone --depth 1 "file://${REPO_ROOT}" "${TEMP_DIR}"

# Isolate temporary files if needed, preserving local caches for offline speed
export UV_LINK_MODE="copy"

# If working directory has changes, overlay them to verify pending deliverables
if [ -n "$(git -C "${REPO_ROOT}" status --porcelain 2>/dev/null || true)" ]; then
    echo "==> Overlaying working tree modifications for verification..."
    git -C "${REPO_ROOT}" ls-files -m -o --exclude-standard | while read -r f; do
        if [ -f "${REPO_ROOT}/${f}" ]; then
            mkdir -p "${TEMP_DIR}/$(dirname "${f}")"
            cp -p "${REPO_ROOT}/${f}" "${TEMP_DIR}/${f}"
        fi
    done
fi

cd "${TEMP_DIR}"

echo "==> 2. Running pnpm setup..."
pnpm setup

echo "==> 3. Verifying code formatting (pnpm format:check)..."
pnpm format:check

echo "==> 4. Running code quality linters (pnpm lint)..."
pnpm lint

echo "==> 5. Running static type checking (pnpm typecheck)..."
pnpm typecheck

echo "==> 6. Running unit & integration tests (pnpm test)..."
pnpm test

echo "==> 7. Running restart-resilient demo (pnpm demo:fake)..."
pnpm demo:fake

echo "==> 8. Building web and packages (pnpm build)..."
pnpm build

echo "========================================================================"
echo "✔ Clean clone verification gate PASSED all quality checks!"
echo "========================================================================"
