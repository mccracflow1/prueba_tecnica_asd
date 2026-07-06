# Usage

## CLI cookbook

All examples assume the Azure env vars are set (run `git-diff-analyzer init` then edit
`.env`). On Windows, substitute
`.venv\Scripts\python.exe -m git_diff_analyzer.interfaces.cli` for `git-diff-analyzer` if
the console-script shim is unavailable.

### 1. Basic review (all formats)

```bash
git-diff-analyzer analyze --repo . --base main --head HEAD
# writes ./out/report.md, ./out/results.sarif, ./out/report.json
```

### 2. Single format

```bash
git-diff-analyzer analyze --repo . --base main --head HEAD --format md --output ./review
```

### 3. Fail the build on high-severity findings (CI gate)

```bash
git-diff-analyzer analyze --repo . --base main --head HEAD --fail-on high
# exit 1 if any finding is >= high; exit 0 otherwise
```

### 4. SARIF only, for GitHub code scanning

```bash
git-diff-analyzer analyze --repo . --base "$BASE_SHA" --head "$HEAD_SHA" \
    --format sarif --output ./out
# upload ./out/results.sarif to code scanning
```

### 5. Offline advisories (air-gapped)

```bash
git-diff-analyzer analyze --repo . --base main --head HEAD \
    --advisory-snapshot ./advisories.json
# uses the snapshot instead of live osv.dev
```

### 6. Custom ref range (tags, SHAs)

```bash
git-diff-analyzer analyze --repo . --base v1.2.0 --head v1.3.0 --format json
git-diff-analyzer analyze --repo . --base 1a2b3c4 --head 9f8e7d6
```

### 7. Cap parallelism (protect Azure TPM)

```bash
git-diff-analyzer analyze --repo . --base main --head HEAD --max-concurrency 2
```

### 8. Scaffold config

```bash
git-diff-analyzer init            # write .env.example (skips if it exists)
git-diff-analyzer init --force    # overwrite an existing .env.example
GITDA_HOME=/etc/gitda git-diff-analyzer init   # write into GITDA_HOME
```

### 9. Version / diagnostics

```bash
git-diff-analyzer version
# git-diff-analyzer 0.1.0
# langchain <x>
# langgraph <x>
# azure deployment: <name or (unset)>
```

## Flags

| Flag | Default | Purpose |
| --- | --- | --- |
| `--repo`, `-r` | `.` | Path to the git working tree |
| `--base`, `-b` | *(required)* | Base ref (SHA, branch, tag) |
| `--head` | *(required)* | Head ref (SHA, branch, tag) |
| `--format`, `-f` | `all` | `md` \| `sarif` \| `json` \| `all` |
| `--output`, `-o` | `./out` | Output directory |
| `--fail-on` | `none` | `none` \| `info` \| `low` \| `medium` \| `high` \| `critical` |
| `--advisory-snapshot` | *(none)* | Path to an offline advisory JSON (else live osv.dev) |
| `--max-concurrency` | `4` | Parallel lens cap |

## Exit codes

| Code | Meaning |
| --- | --- |
| `0` | At least one renderer succeeded and `--fail-on` was not exceeded. |
| `1` | `--fail-on` threshold exceeded (renderers still succeeded). |
| `2` | Missing env vars, non-git repo, pipeline failure, or every renderer failed. |

## Output file naming

With `--output DIR`: `DIR/report.md`, `DIR/results.sarif`, `DIR/report.json`. Each renderer
runs independently — one renderer failing does not block the others (the failure is
reported on stderr and, if *every* renderer failed, the process exits 2).

Progress and status go to **stderr**; **stdout** stays empty for `analyze` (only `version`
writes to stdout), so `analyze` composes cleanly in pipelines.

## Environment variables

| Variable | Required | Purpose |
| --- | --- | --- |
| `AZURE_OPENAI_API_KEY` | yes | Azure OpenAI API key |
| `AZURE_OPENAI_ENDPOINT` | yes | Azure resource endpoint |
| `AZURE_OPENAI_DEPLOYMENT_NAME` | yes | Chat deployment name |
| `OPENAI_API_VERSION` | no | API version (default `2025-04-01-preview`) |
| `GITDA_HOME` | no | Directory `init` writes `.env.example` into |
| `GITDA_RUN_E2E` | no | Set `1` to enable the real-Azure e2e test |

## Cost control

Azure calls cost money; the tool has no hard cap (by design) but you can bound spend:

- **Small ref ranges** — review one PR at a time, not a whole branch history.
- **`--max-concurrency`** — lower it to smooth TPM spikes.
- **Trivial diffs** are auto-scoped by the planner to just `bugs_and_defects` +
  `best_practices`.
- **`--advisory-snapshot`** avoids live osv.dev network calls entirely.
- The planner emits soft cost warnings (on stderr and in `ReviewReport.warnings`) for very
  large diffs so you can `Ctrl-C` before spending.
