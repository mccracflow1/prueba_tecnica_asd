# CLI Interface Specification

## Purpose

Defines the `typer` CLI: subcommands (`analyze`, `init`, `version`), flags, the `--fail-on` severity gate, and exit-code contract (`0` clean, `1` gate failure, `2` env/config error).

## Requirements

### Requirement: typer Application Skeleton

The CLI MUST be a `typer.Typer` application exposing exactly three subcommands: `analyze`, `init`, `version`. Unknown subcommands SHALL print help and exit non-zero.

#### Scenario: version subcommand prints build metadata

- GIVEN the package is installed
- WHEN the user runs `git-diff-analyzer version`
- THEN stdout shows the package version, LangGraph + LangChain versions, and the configured Azure deployment

### Requirement: analyze Subcommand Flags

`analyze` MUST accept:

| Flag | Required | Default | Purpose |
|------|----------|---------|---------|
| `--repo` | yes | `.` | Git working tree path |
| `--base` | yes | — | Base ref |
| `--head` | yes | — | Head ref |
| `--format` | no | `md` | `md \| sarif \| json \| all` |
| `--output` | no | `./report.md` | Output path or dir |
| `--fail-on` | no | `none` | `none \| info \| low \| medium \| high \| critical` |

Flags SHALL be validated before any LLM call; invalid values MUST exit 2.

#### Scenario: --format all writes three files

- GIVEN `--format all --output ./out`
- WHEN the run completes
- THEN `./out/report.md`, `./out/results.sarif`, `./out/report.json` exist

#### Scenario: SARIF output uses results.sarif filename

- GIVEN `--format sarif`
- WHEN the run completes
- THEN `results.sarif` exists in the current directory

### Requirement: Environment Validation and Exit Code 2

Before invoking the orchestrator, the CLI MUST verify `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`, and `AZURE_OPENAI_DEPLOYMENT` are present. Missing values SHALL trigger exit 2 with a message naming the variable and pointing at `init`.

#### Scenario: Missing AZURE_OPENAI_API_KEY exits 2 with actionable message

- GIVEN `AZURE_OPENAI_API_KEY` is unset
- WHEN the user runs `git-diff-analyzer analyze --base main --head HEAD`
- THEN exit code is 2 and stderr names the missing variable and the `init` command

#### Scenario: Non-git repository exits 2

- GIVEN `--repo` has no `.git`
- WHEN `analyze` runs
- THEN exit code is 2 and stderr explains the path is not a working tree

### Requirement: --fail-on Gate and Exit Codes

The CLI MUST compare the maximum emitted severity against `--fail-on`. Exit codes:

| Condition | Exit code |
|-----------|-----------|
| No finding at or above `--fail-on` | `0` |
| At least one finding ≥ `--fail-on` | `1` |
| Config/env/repo error | `2` |

Threshold order: `none < info < low < medium < high < critical`.

#### Scenario: Clean run with --fail-on high exits 0

- GIVEN max severity `medium`
- WHEN the gate evaluates
- THEN exit code is `0`

#### Scenario: HIGH finding with --fail-on high exits 1

- GIVEN findings include `high` and `--fail-on high`
- WHEN the gate evaluates
- THEN exit code is `1` and failing severities are listed on stderr

#### Scenario: --fail-on none always exits 0

- GIVEN any report and `--fail-on none`
- WHEN the gate evaluates
- THEN exit code is `0`

### Requirement: init Subcommand Writes .env.example

`init` MUST write `.env.example` to the current directory with placeholder values for every required variable, MUST NOT overwrite an existing `.env.example` unless `--force` is passed, and SHALL exit 0 on success.

#### Scenario: Fresh project receives .env.example

- GIVEN no `.env.example` exists
- WHEN `init` runs
- THEN `.env.example` exists with every required variable and exit code is `0`

#### Scenario: Existing .env.example preserved unless --force

- GIVEN `.env.example` exists with custom content
- WHEN `init` runs without `--force`
- THEN the file is unchanged and exit code is `0`

### Requirement: Logging and Output Streams

`analyze` SHALL write progress to stderr and the report to `--output` (or canonical filenames for `all`). Stdout SHALL stay empty except for `version`.