# Diff-Analysis Orchestration Specification

## Purpose

Coordinates the end-to-end git-diff review pipeline: load the diff via a `GitPort`, chunk it with a two-tier strategy, dynamically plan lenses from the resulting `DiffScope`, fan out execution through a LangGraph `StateGraph`, reduce findings into a single `ReviewReport`, and hand off to a renderer. Owns the planner heuristics and concurrency contract.

## Requirements

### Requirement: Load Diff Through GitPort

The orchestrator MUST obtain the diff through the `GitPort` protocol abstraction (subprocess-backed, swappable for tests) using `--base` and `--head` refs and SHALL surface `GitPortError` with the original stderr when the git invocation fails.

#### Scenario: Standard commit-range diff

- GIVEN a git repo and valid `--base` / `--head` refs
- WHEN the orchestrator requests the diff
- THEN `GitPort.load_diff` returns a `Diff` with deterministic hunks ordered by file path

#### Scenario: Non-git directory requested

- GIVEN a path that is not a git working tree
- WHEN the orchestrator invokes `GitPort.load_diff`
- THEN the orchestrator raises `GitPortError` carrying the stderr context

### Requirement: Two-Tier Chunk Strategy

The orchestrator MUST split the `Diff` first by file, then by hunk group (≤ `CHUNK_MAX_LINES` hunks per chunk, fallback to per-hunk split when a single hunk exceeds the cap). Empty diffs SHALL produce zero chunks.

#### Scenario: Tiny diff yields one chunk per file

- GIVEN a diff of 4 lines across 2 files
- WHEN chunking runs
- THEN the orchestrator produces exactly 2 chunks, one per file

#### Scenario: Empty diff yields no chunks

- GIVEN an empty `Diff`
- WHEN chunking runs
- THEN the result is `[]` and downstream planning yields zero lenses

### Requirement: Dynamic Planner From DiffScope

The orchestrator MUST call `planner.plan_lenses(scope)` and SHALL apply the locked heuristics: ≤5 lines / 1 file → `bugs` + `best_practices` sequential; ≤100 lines → 6 lenses parallel, ≤1 chunk/lens; ≤1 000 lines → 6 lenses parallel, ≤4 chunks/lens; otherwise 6 lenses parallel, ≤8 chunks/lens. `library_audit` SHALL run whenever any manifest file is present in the diff, independent of size.

#### Scenario: Trivial diff runs reduced sequential set

- GIVEN a 3-line, 1-file diff with no manifest
- WHEN `plan_lenses` is called
- THEN the plan contains exactly `bugs` and `best_practices` with `parallel=False`

#### Scenario: Manifest changed forces library audit

- GIVEN a 12-line diff that includes `package.json`
- WHEN `plan_lenses` is called
- THEN the plan includes `library_audit` regardless of the size bracket

### Requirement: LangGraph StateGraph Fan-Out and Reduce

The orchestrator MUST build a `StateGraph` whose lens nodes fan out in parallel (static graph, dynamic node selection per plan) and SHALL reduce node outputs via `operator.add` over `findings`. The graph MUST invoke with `RunnableConfig(max_concurrency=...)` derived from plan size and environment.

#### Scenario: Mid-size diff runs all 6 lenses in parallel

- GIVEN a 400-line diff and a plan with 6 lenses × 2 chunks
- WHEN the graph is invoked
- THEN `max_concurrency` is set and findings from every lens node appear in the reduced state exactly once

#### Scenario: Concurrent invocation respects max_concurrency

- GIVEN `max_concurrency=2` from a constrained TPM environment
- WHEN 6 lens nodes are scheduled
- THEN at most 2 lens nodes execute simultaneously (verifiable via instrumentation)

### Requirement: Render Reduced Report

The orchestrator MUST pass the reduced `ReviewReport` to the renderer selected by the CLI (`md | sarif | json | all`) and SHALL exit before render when the diff is empty (empty report returned directly).

#### Scenario: Full pipeline emits one report per requested format

- GIVEN a populated `ReviewReport` and CLI `--format all`
- WHEN render runs
- THEN exactly 3 files are written: `report.md`, `results.sarif`, `report.json`