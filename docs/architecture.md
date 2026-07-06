# Architecture

`git-diff-analyzer` is a hexagonal (ports-and-adapters) Python 3.12 package. The domain is
framework-free; every external concern (LLM, git, HTTP, rendering) sits behind a `Protocol`
port and is injected at the composition root (the CLI).

## Layered overview

```
CLI (typer)                          interfaces/  — composition root
   |
   v
LangGraph StateGraph:                application/
   prepare_diff -> plan_lenses
       -> (6 code lenses  ||  library_audit)
       -> synthesize -> renderers
   |
   v
Domain: entities + Protocol ports    domain/      — no framework deps
   |
   v
Infrastructure adapters:             infrastructure/
   Azure LLM gateway · git subprocess · manifest parsers ·
   osv.dev live/offline advisories · Markdown/SARIF/JSON renderers
```

## The graph

The pipeline is a LangGraph `StateGraph` (`application/graph/graph_builder.py:build_full_graph`):

```
                 +--> lens_best_practices --------+
                 +--> lens_improvements ----------+
prepare_diff --> +--> lens_feature_identification-+
    |            +--> lens_bugs_and_defects ------+--> synthesize --> END
plan_lenses ---> +--> lens_maintainability_risk --+       (+ renderers)
                 +--> lens_future_problems -------+
                 +--> library_audit (non-LLM) ----+
```

- `prepare_diff` loads the diff via `GitPort`, chunks it, and short-circuits an empty diff
  with a stub report.
- `plan_lenses` runs `application/planner.py` heuristics to choose which lenses run and how
  many chunks each receives (`DiffScope` → `LensPlan`).
- The six LLM lens nodes and the non-LLM `library_audit` node are siblings; LangGraph's
  Pregel model runs them in the same superstep (concurrently).
- `synthesize` reduces the accumulated `LensSection`s + `LibraryRef`s into one
  `ReviewReport`, then writes one artefact per configured renderer to `--output`.

## Hexagonal boundary (import-linter)

`.importlinter` enforces two contracts:

1. **`hex-domain`** — a strict layer order `interfaces > application > infrastructure > domain`.
   `interfaces` (the CLI) is the composition root and may import everything below it;
   `application` and `infrastructure` are independent siblings over `domain` (ports live in
   `domain.ports`, so neither imports the other); `domain` imports nothing.
2. **`no-llm-in-domain`** — bans `langchain*`, `langgraph`, `langchain_openai`, `openai`,
   `httpx`, `tenacity`, `git`, and `typer` from `domain/**` and `application/ports.py`.

The contracts run in CI (`uv run lint-imports`) so a boundary violation fails the build.

## LangGraph concurrency model

Parallel sibling nodes execute in a single Pregel **superstep**. Each writer appends to a
reducer channel declared with `Annotated[list[...], operator.add]` in `AgentState`
(`lens_findings`, `lens_sections`, `model_usage`, `libraries`, `warnings`,
`render_failures`). LangGraph merges the partial updates deterministically. The parallel
lens cap flows through `RunnableConfig` (`config={"max_concurrency": N}`); the planner
computes `N` rather than hard-coding it.

## Determinism

- All LLM calls use `temperature=0`.
- `Finding.id` is a stable hash of `(diff + lens + finding_text)`, so re-running the same
  diff yields the same ids.
- Renderers are pure functions of the `ReviewReport` — two renders of the same report are
  byte-identical (the Markdown footer uses the report's own `finished_at`, never
  wall-clock time).
- Azure output is not byte-identical across deployments, so the report also carries an
  `execution_id` + deployment name for traceability.

## Pluggability (dependency inversion)

Every adapter is swappable via its port — inject a different implementation at the CLI /
graph-builder call site:

| Port (`domain/ports`) | Default adapter | Swap for |
| --- | --- | --- |
| `LLMGateway` | `AzureChatOpenAIGateway` | any chat provider / a test stub |
| `GitPort` | `SubprocessGitPort` | a libgit2 binding, a fixture repo |
| `VersionAdvisoryPort` | `OsvDevAdvisory` (live) | `OfflineSnapshotAdvisory` (air-gapped) |
| `ManifestParserPort` | per-ecosystem parsers | additional ecosystems via the registry |
| `ReportRenderer` | Markdown / SARIF / JSON | any custom output format |
