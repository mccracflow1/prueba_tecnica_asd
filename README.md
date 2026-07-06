# git-diff-analyzer

Multi-agent git diff reviewer built on LangChain + Azure OpenAI. Produces consistent, actionable findings across six code-review lenses plus a non-LLM library-version audit, rendered as Markdown, SARIF 2.1.0, and JSON.

**Status: bootstrapping** — see [`openspec/changes/multi-agent-git-diff-analyzer/tasks.md`](openspec/changes/multi-agent-git-diff-analyzer/tasks.md) for the seven-PR rollout plan. This repository currently contains the skeleton + CI guard rails (PR-1). Application code lands in PR-2 … PR-7.

## Install

```bash
# Prereqs: Python 3.12, uv (https://github.com/astral-sh/uv)
bash scripts/setup_dev.sh     # idempotent: uv sync + import-linter pre-commit hook
# or
just setup                    # same thing, via justfile
```

## Configure

Copy the env template and fill in Azure OpenAI credentials:

```bash
cp .env.example .env
$EDITOR .env
```

Required Azure env vars (see [the LangChain AzureChatOpenAI reference](https://reference.langchain.com/python/langchain-openai/chat_models/azure/AzureChatOpenAI)):

| Variable | Purpose |
| --- | --- |
| `AZURE_OPENAI_API_KEY` | API key for the Azure OpenAI resource |
| `AZURE_OPENAI_ENDPOINT` | e.g. `https://your-resource.openai.azure.com/` |
| `AZURE_OPENAI_DEPLOYMENT_NAME` | Deployed chat model (e.g. `gpt-4o`) |
| `OPENAI_API_VERSION` | Pinned API version (default `2025-04-01-preview`) |

The optional `GITDA_RUN_E2E=1` flag enables end-to-end tests that hit real Azure endpoints; default is `0` (skipped).

## Usage

> The CLI is currently a placeholder (`git-diff-analyzer v0.1.0 — bootstrapping`). The full `analyze`, `init`, `version` subcommands ship in PR-7.

```bash
uv run git-diff-analyzer
# git-diff-analyzer v0.1.0 — bootstrapping
```

Planned invocation once PR-7 lands:

```bash
uv run git-diff-analyzer analyze --repo . --base main --head HEAD --format all --output ./report
uv run git-diff-analyzer init    # write a .git-diff-analyzer.toml with sane defaults
uv run git-diff-analyzer version
```

## Development

```bash
just ci            # lint + typecheck + import-linter + tests
just lint          # ruff
just typecheck     # mypy --strict
just lint-imports  # import-linter hex-boundary contract
just test          # pytest
```

CI runs the same four gates on `windows-latest` and `ubuntu-latest` for every push and PR to `main` and `feature/multi-agent-analyzer`.

## Architecture

Hexagonal layout (enforced by `import-linter`):

```
src/git_diff_analyzer/
├── domain/            # entities + Protocol ports (no framework deps)
├── application/       # use cases + LangGraph StateGraph + planner + lens specs
├── infrastructure/    # Azure OpenAI, git subprocess, manifests, advisories, renderers
└── interfaces/        # typer CLI
```

See [`docs/architecture.md`](openspec/changes/multi-agent-git-diff-analyzer/design.md) (added in PR-7) for the full design rationale.

## License

Proprietary.