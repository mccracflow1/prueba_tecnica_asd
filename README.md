# git-diff-analyzer

Multi-agent git diff reviewer built on LangChain + Azure OpenAI. It reviews the diff
between two git refs through six LLM code-review lenses plus a non-LLM library-version
audit, aggregates the findings into a single `ReviewReport`, and renders that report as
Markdown, SARIF 2.1.0, and JSON.

## Status

**v0.1.0 MVP.** Complete: 7 lenses (6 code + library-version audit), dynamic planner,
LangGraph parallel fan-out, live `osv.dev` advisories (with offline snapshot fallback),
Markdown + SARIF + JSON renderers, and the typer CLI with a `--fail-on` CI gate.

## Install

```bash
# Prereqs: Python 3.12, uv (https://github.com/astral-sh/uv)
uv tool install .          # installs the `git-diff-analyzer` command
# or, from source for development:
uv sync --extra dev
```

`pip install .` works too if you prefer pip.

## Configure

Scaffold and fill in the Azure OpenAI credentials:

```bash
git-diff-analyzer init     # writes .env.example
cp .env.example .env
$EDITOR .env
```

Required Azure env vars (see the
[AzureChatOpenAI reference](https://reference.langchain.com/python/langchain-openai/chat_models/azure/AzureChatOpenAI)):

| Variable | Purpose |
| --- | --- |
| `AZURE_OPENAI_API_KEY` | API key for the Azure OpenAI resource |
| `AZURE_OPENAI_ENDPOINT` | e.g. `https://your-resource.openai.azure.com/` |
| `AZURE_OPENAI_DEPLOYMENT_NAME` | Deployed chat model (e.g. `gpt-4o`) |
| `OPENAI_API_VERSION` | Pinned API version (default `2025-04-01-preview`) |

Set `GITDA_RUN_E2E=1` to enable the end-to-end test that hits real Azure endpoints;
default is `0` (skipped).

## Usage

```bash
git-diff-analyzer analyze \
    --repo /path/to/repo \
    --base main \
    --head feature-branch \
    --format all \
    --output ./out \
    --fail-on high
```

On Windows, if the console-script shim is unavailable, invoke the module directly:

```powershell
.venv\Scripts\python.exe -m git_diff_analyzer.interfaces.cli analyze --repo . --base main --head HEAD
```

### Subcommands

| Command | Purpose |
| --- | --- |
| `analyze` | Run the multi-agent review over `base..head` and render the report. |
| `init` | Write a `.env.example` (pass `--force` to overwrite). |
| `version` | Print the package + LangChain/LangGraph versions and the Azure deployment. |

### Output files

With `--output ./out` the renderers write canonical filenames:

| Format | File |
| --- | --- |
| Markdown | `./out/report.md` |
| SARIF 2.1.0 | `./out/results.sarif` |
| JSON | `./out/report.json` |

### Exit codes

| Code | Meaning |
| --- | --- |
| `0` | Success — at least one renderer succeeded and `--fail-on` was not exceeded. |
| `1` | `--fail-on` threshold exceeded (renderers still succeeded). |
| `2` | Unrecoverable error — missing env vars, non-git repo, pipeline failure, or every renderer failed. |

`--fail-on` levels are ordered `none < info < low < medium < high < critical`. The gate
compares the maximum emitted severity against the threshold.

### CI integration (GitHub Actions)

```yaml
- name: Review the diff
  run: |
    uv tool install .
    git-diff-analyzer analyze \
      --repo . \
      --base "${{ github.event.pull_request.base.sha }}" \
      --head "${{ github.sha }}" \
      --format sarif \
      --output ./out \
      --fail-on high
  env:
    AZURE_OPENAI_API_KEY: ${{ secrets.AZURE_OPENAI_API_KEY }}
    AZURE_OPENAI_ENDPOINT: ${{ secrets.AZURE_OPENAI_ENDPOINT }}
    AZURE_OPENAI_DEPLOYMENT_NAME: ${{ secrets.AZURE_OPENAI_DEPLOYMENT_NAME }}

- name: Upload SARIF to code scanning
  uses: github/codeql-action/upload-sarif@v3
  with:
    sarif_file: ./out/results.sarif
```

## Development

```bash
just ci            # lint + typecheck + import-linter + tests
just lint          # ruff
just typecheck     # mypy --strict
just lint-imports  # import-linter hex-boundary contract
just test          # pytest (coverage gate ≥ 80%)
```

## Architecture

Hexagonal layout (enforced by `import-linter`):

```
src/git_diff_analyzer/
├── domain/            # entities + Protocol ports (no framework deps)
├── application/       # planner + LangGraph StateGraph + lens specs
├── infrastructure/    # Azure OpenAI, git subprocess, manifests, advisories, renderers
└── interfaces/        # typer CLI (composition root)
```

Further reading:

- [`docs/architecture.md`](docs/architecture.md) — layers, LangGraph concurrency, determinism, pluggability.
- [`docs/lenses.md`](docs/lenses.md) — the 7 lenses, severities, and skip rules.
- [`docs/usage.md`](docs/usage.md) — CLI cookbook, exit codes, cost control.

## License

Proprietary.
