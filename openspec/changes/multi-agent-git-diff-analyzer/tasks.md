# Tasks: Multi-Agent Git Diff Analyzer

## Review Workload Forecast

| Field | Value |
|---|---|
| Estimated changed lines | 1 800–2 400 |
| 400-line budget risk | **High** |
| Chained PRs recommended | **Yes** |
| Delivery strategy | ask-on-risk |
| Chain strategy | **feature-branch-chain** |
| Tracker branch | `feature/multi-agent-analyzer` |
| Final merge to main | PR-7 only |

Decision needed before apply: Yes
Chained PRs recommended: Yes
Chain strategy: feature-branch-chain
400-line budget risk: High

## Suggested Work Units — atomic by feature

| PR | Feature | Base | Files | Lines | Deps | Merge main? |
|---|---|---|---|---|---|---|
| PR-1 | Bootstrap + CI | `main` | 12 | ~250 | — | **Yes** |
| PR-2 | Diff loader + chunker | tracker | 4+2t | ~300 | PR-1 | No |
| PR-3 | LLM + JSON + 1-lens slice | tracker | 10+3t | ~500 | PR-2 | No |
| PR-4 | Planner + 5 lenses + fan-out | tracker | 8+2t | ~400 | PR-3 | No |
| PR-5 | Library version audit | tracker | 12+3t | ~350 | PR-3 | No |
| PR-6 | Markdown + SARIF | tracker | 4+2t | ~250 | PR-3 | No |
| PR-7 | CLI + docs + e2e | tracker | 8+2t | ~300 | PR-4/5/6 | **Yes** |

`tracker` = `feature/multi-agent-analyzer`. PR-1 → `main`; tracker branched post-merge. PR-2…PR-6 base = tracker. PR-7 merges tracker → `main`, closes chain.

## Phase PR-1: Bootstrap + CI

- [x] 1.1 `uv init` → `pyproject.toml`. V: lock ok.
- [x] 1.2 Hex dirs `src/git_diff_analyzer/{domain,application,infrastructure,interfaces}/` + `__init__.py`. V: 4 dirs.
- [x] 1.3 `.importlinter` hex contract; `ruff.toml`, `mypy.ini`, `pytest.ini`, `.github/workflows/ci.yml`. V: lint-imports 0.
- [x] 1.4 `scripts/setup_dev.sh` + `justfile`; `README.md` skeleton + `.env.example`. V: 0.

## Phase PR-2: Diff loader + chunker

- [x] 2.1 `domain/entities/diff.py` + `domain/ports/git_port.py`. V: pass.
- [x] 2.2 `infrastructure/git/subprocess_git_port.py`: `git diff --numstat` + `--unified=3`. V: order ok.
- [x] 2.3 `application/chunking.py`: ≤4k whole; else `@@ … @@` ±3. V: ok.
- [x] 2.4 Tests: tmp repo; chunking golden; rejects binary. V: green.

## Phase PR-3: LLM + JSON + 1-lens slice

- [x] 3.1 `domain/entities/{review_report,lens}.py` + `domain/ports/{llm_gateway,report_renderer}.py`. V: mypy 0.
- [x] 3.2 `application/lens_specs/bugs_and_defects.py` + `graph/{state,graph_builder}.py` + `nodes/{prepare_diff,lens_node,synthesize}.py`. V: build 0.
- [x] 3.3 `infrastructure/llm/azure_openai_gateway.py` + `renderers/json_renderer.py`. V: env-only.
- [x] 3.4 Integration: stub `LLMGateway` → canned `LensOutput`; JSON roundtrip. V: =golden.

## Phase PR-4: Planner + 5 lenses + fan-out

- [x] 4.1 `application/planner.py` + 4-tier heuristic + boundary tests. V: tiers pass.
- [x] 4.2 `application/lens_specs/{best_practices,improvements,feature_identification,maintainability_risk,future_problems}.py`. V: safe.
- [x] 4.3 `graph/nodes/plan_lenses.py`; extend `graph_builder.py` → 6-lens parallel. V: build 0.
- [x] 4.4 Integration: stub LLM per lens; merge via `operator.add`. V: parallel ok.

## Phase PR-5: Library version audit

- [x] 5.1 `domain/entities/library.py` + `domain/ports/{manifest_parser,version_advisory}.py`. V: mypy 0.
- [x] 5.2 `infrastructure/manifests/{npm,pypi_pyproject,pypi_requirements,cargo,go,maven,nuget,ruby}.py` + `manifest_parser_registry.py`. V: parametrised.
- [x] 5.3 `infrastructure/advisories/{osv_dev,offline_snapshot}.py`: httpx + tenacity + 24h TTL + snapshot fallback. V: 1.
- [x] 5.4 `application/lens_specs/library_version_audit.py` + `graph/nodes/library_audit.py` + tests. V: green.

## Phase PR-6: Markdown + SARIF

- [x] 6.1 `infrastructure/renderers/markdown_renderer.py`: severity DESC then confidence DESC. V: ok.
- [x] 6.2 `infrastructure/renderers/sarif_renderer.py` (2.1.0) + `tests/golden/sarif-schema.json`. V: jsonschema 0.
- [x] 6.3 Tests: golden `ReviewReport`; SARIF `jsonschema`; ruleId ↔ Finding.id. V: 0.

## Phase PR-7: CLI + docs + e2e

- [x] 7.1 `interfaces/cli.py`: typer `analyze` (`--repo --base --head --format {md,sarif,json,all} --output --fail-on`), `init`, `version`. V: 3 subs.
- [x] 7.2 Exit: per-renderer isolated; 0 if ≥1 ok, 2 if ALL failed; `--fail-on` post-render. V: matrix 0.
- [x] 7.3 `README.md` finalize + `docs/{architecture,lenses,usage}.md`. V: 0.
- [x] 7.4 E2E `GITDA_RUN_E2E=1`; real Azure. V: skip+run.
- [ ] 7.5 `pytest --cov` ≥80 %; `ruff`; `mypy`; `lint-imports`; SARIF; merge tracker → `main`; archive. V: 0.