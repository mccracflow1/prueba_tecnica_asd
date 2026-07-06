# Proposal: Multi-Agent Git Diff Analyzer

> No prior specs exist — `openspec/specs/` is empty. All capabilities below are net-new.

## Intent

Team PR review today is manual, slow, and inconsistent — reviewers apply different lenses and miss issues under time pressure. This change delivers an automated multi-lens git-diff reviewer (LangChain + Azure OpenAI) that produces consistent, actionable findings with severity, confidence, and suggested fixes, prioritising criticals for fast PR triage.

## Scope

### In Scope
- LangGraph `StateGraph` orchestration: prepare → plan → parallel fan-out → synthesize → render.
- 6 LLM code lenses + 1 non-LLM library-version audit.
- Live `osv.dev` advisories (TTL cache + graceful degradation; offline snapshot fallback).
- Markdown + SARIF 2.1.0 + JSON renderers.
- typer CLI (`analyze`, `init`, `version`) with `--fail-on` CI gate (exit 0/1/2).
- Hexagonal `domain`/`application`/`infrastructure`/`interfaces` layout; docs + README.

### Out of Scope
- Hosted web UI; per-PR GitHub comment posting; learn-from-feedback loop; multi-repo comparison.

## Capabilities

### New Capabilities
- `diff-analysis-orchestration`: load, chunk, plan (dynamic lens/chunk selection), fan-out, and reduce the review.
- `multi-lens-review`: the 6 code lenses (best-practices, improvements, feature-id, bugs, maintainability, future-problems).
- `library-version-audit`: manifest parsing + osv.dev lookup + outdated/EOL/vuln flagging.
- `report-rendering`: Markdown + SARIF 2.1.0 + JSON output.
- `cli-interface`: typer CLI subcommands + `--fail-on` severity gate.

### Modified Capabilities
- None (no prior specs).

## Approach
- LangGraph `StateGraph`: static parallel fan-out of 6 lens nodes + independent `library_audit`, reduced via `operator.add`.
- `application/planner.py` dynamically selects lenses + chunks/lens from `DiffScope` heuristics; `max_concurrency` derived, not hard-coded.
- Each lens = `langchain.agents.create_agent` on `AzureChatOpenAI.with_structured_output(ProviderStrategy(LensOutput))`, `temperature=0`.
- Azure via env-only config; `git` via subprocess `GitPort`; manifests via per-ecosystem parsers.
- SARIF 2.1.0 validated against official schema in CI.
- TDD deferred (no runner yet): add `pytest`/`ruff`/`mypy` and re-validate in sdd-init follow-up.

## Affected Areas

| Area | Impact | Description |
|------|--------|-------------|
| `pyproject.toml`, `uv.lock` | New | uv-managed manifest + deps |
| `src/git_diff_analyzer/domain/` | New | Entities + Protocol ports |
| `src/git_diff_analyzer/application/` | New | Use case, LangGraph graph, planner, lens specs |
| `src/git_diff_analyzer/infrastructure/` | New | Azure, git, manifests, osv.dev, renderers |
| `src/git_diff_analyzer/interfaces/cli.py` | New | typer CLI |
| `tests/`, `docs/`, `README.md` | New | Tests, golden fixtures, docs |

## Risks

| Risk | Likelihood | Mitigation |
|------|------------|------------|
| Azure quota/TPM spikes | Med | `max_concurrency`, tenacity backoff, clean CLI error |
| LLM non-determinism | Med | `temperature=0`; emit `execution_id`+deployment; no byte-identical promise |
| Structured-output schema drift | Med | Pin `api_version`; `--api-version` override |
| Prompt-injection via diff | Med | Fixed system guard; escape role tokens; treat diff as data |
| Hex boundary erosion | Low | import-linter CI ban on `langchain*`/`git` into domain |
| osv.dev unavailability | Med | TTL cache + retry + graceful degrade + offline fallback |

## Rollback Plan
- `git revert` the change commit(s).
- Remove `~/.local/bin/git-diff-analyzer` shim if installed (`uv tool uninstall`).
- After archive, delete `openspec/changes/multi-agent-git-diff-analyzer/`.

## Dependencies
`langchain>=0.3`, `langgraph>=0.3`, `langchain-openai>=0.2`, `pydantic>=2.7`, `typer>=0.12`, `httpx>=0.27`, `tenacity>=8.2`, `pytest>=8`, `pytest-asyncio>=0.23`, `respx>=0.21`, `ruff>=0.5`, `mypy>=1.10`.

## Success Criteria
- [ ] ≥ 80% coverage on new code.
- [ ] All 6 lenses produce findings on a golden fixture.
- [ ] SARIF output validates against the official 2.1.0 schema.
- [ ] CLI exit codes match `--fail-on` spec (0/1/2).
- [ ] Planner heuristics covered by unit tests.
- [ ] README + `docs/architecture.md` + `docs/lenses.md` published.
