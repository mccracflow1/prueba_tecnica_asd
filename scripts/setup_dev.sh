#!/usr/bin/env bash
# scripts/setup_dev.sh — idempotent dev environment bootstrap for git-diff-analyzer.
#
# Usage:
#   bash scripts/setup_dev.sh
#
# What it does (every step is idempotent):
#   1. Ensures `uv` is on PATH (downloads to ~/.local/bin if missing).
#   2. Installs Python 3.12 via uv (if missing).
#   3. Runs `uv sync --all-extras` to install runtime + dev dependencies.
#   4. Registers the import-linter contract as a pre-commit hook (no-op if absent).

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

log() { printf "\033[1;34m[setup_dev]\033[0m %s\n" "$*"; }

# 1. Ensure uv is available.
if ! command -v uv >/dev/null 2>&1; then
  log "uv not found on PATH; installing to ~/.local/bin"
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
fi
log "uv: $(uv --version)"

# 2. Ensure Python 3.12 is available.
log "Ensuring Python 3.12 is installed"
uv python install 3.12 >/dev/null

# 3. Sync dependencies (runtime + dev extras).
log "Running uv sync --all-extras"
uv sync --all-extras

# 4. Register import-linter as a pre-commit hook (best-effort; ignore if no .git).
if [ -d "$REPO_ROOT/.git" ]; then
  HOOK_DIR="$REPO_ROOT/.git/hooks"
  mkdir -p "$HOOK_DIR"
  cat > "$HOOK_DIR/pre-commit" <<'HOOK'
#!/usr/bin/env bash
# Auto-installed by scripts/setup_dev.sh — runs import-linter before commit.
set -e
uv run lint-imports
HOOK
  chmod +x "$HOOK_DIR/pre-commit"
  log "Installed pre-commit hook -> lint-imports"
else
  log "No .git directory; skipping pre-commit hook registration"
fi

log "Done. Next: just lint && just typecheck && just test"