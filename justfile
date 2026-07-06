# justfile — task runner for git-diff-analyzer.
# Install just: https://github.com/casey/just

set shell := ["bash", "-cu"]

# Default recipe: print the available commands.
default:
    @just --list

# Install all dev dependencies + register the import-linter pre-commit hook.
setup:
    @bash scripts/setup_dev.sh

# Run ruff lint.
lint:
    @uv run ruff check .

# Run mypy strict type-check.
typecheck:
    @uv run mypy .

# Run import-linter (hex-boundary contract).
lint-imports:
    @uv run lint-imports

# Run the pytest suite.
test:
    @uv run pytest

# Aggregate: lint + typecheck + import-linter + tests. Mirrors CI.
ci: lint typecheck lint-imports test
    @echo "ci: all green"