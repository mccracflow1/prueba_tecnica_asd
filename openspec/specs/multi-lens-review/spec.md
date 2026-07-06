# Multi-Lens Review Specification

## Purpose

Defines the six LLM-driven code-review lenses (best-practices, improvements, feature-identification, bugs-and-defects, maintainability-risk, future-problems) and the contract every lens node MUST satisfy: bind to `AzureChatOpenAI.with_structured_output(ProviderStrategy(LensOutput))` with `temperature=0`, emit a `list[Finding]`, and participate in the orchestrator's retry / skip / schema-enforcement rules.

## Requirements

### Requirement: Lens Catalogue

The system MUST provide exactly six lenses with the locked identifiers shown below. Each lens SHALL accept a chunk prompt + diff context and SHALL return `list[Finding]`.

| Identifier | Focus |
|------------|-------|
| `best_practices` | Idiomatic style for the language in the diff |
| `improvements` | Concrete refactors that improve clarity/perf |
| `feature_identification` | New functionality introduced by the diff |
| `bugs` | Likely defects, off-by-one, null handling, races |
| `maintainability` | Coupling, dead code, complexity hotspots |
| `future_problems` | Forward-looking risks (deprecation, scaling) |

#### Scenario: All six lenses return findings on a golden fixture

- GIVEN a golden fixture diff with at least one issue per lens category
- WHEN each lens runs once
- THEN every lens returns a non-empty `list[Finding]`

### Requirement: Structured Output Enforcement

Each lens MUST be implemented via `langchain.agents.create_agent` bound with `with_structured_output(ProviderStrategy(LensOutput))`. The `LensOutput` schema SHALL be `list[Finding]` and the provider MUST reject malformed responses; rejected responses SHALL be surfaced as `LensSchemaError`.

#### Scenario: Malformed JSON is rejected by ProviderStrategy

- GIVEN the model returns output not matching the `LensOutput` schema
- WHEN the lens node completes
- THEN the node raises `LensSchemaError` carrying the raw model output and no findings leak downstream

### Requirement: Finding Schema

Every `Finding` MUST include `id` (stable UUID v4), `lens` (one of the six identifiers), `severity` (`critical|high|medium|low|info`), `confidence` (0.0–1.0), `evidence` (file path + hunk hash), `message`, and MAY include `suggested_fix`. `confidence` SHALL always be present; `suggested_fix` SHALL be present iff the lens author can supply a deterministic patch.

#### Scenario: Confidence always populated, suggested_fix optional

- GIVEN any lens invocation
- WHEN a `Finding` is returned
- THEN `confidence` is non-null and `suggested_fix` is present exactly when the lens materialised a patch

#### Scenario: Evidence traces to diff hunk

- GIVEN a finding produced from a specific chunk
- WHEN the finding is inspected
- THEN `evidence.file` matches a path in the chunk and `evidence.hunk_hash` equals the SHA-256 of the source hunk

### Requirement: Retry on Rate Limit

Each lens node MUST honour a `retry_policy` that retries on `RateLimitError` with exponential back-off (tenacity), capped at `MAX_LENS_RETRIES` attempts. Non-retryable errors SHALL propagate without retry.

#### Scenario: Transient 429 triggers retry, succeeds within budget

- GIVEN Azure returns 429 on the first call and 200 on the second
- WHEN the lens node runs
- THEN it retries and produces findings within `MAX_LENS_RETRIES` total attempts

#### Scenario: Persistent 429 exhausts budget then fails

- GIVEN Azure returns 429 on every attempt
- WHEN the lens node runs
- THEN it raises `LensRateLimitError` after `MAX_LENS_RETRIES` attempts

### Requirement: Disabled Lens Skip

A lens MUST be skipped cleanly (no node execution, no findings) when absent from the plan. The reduce step SHALL NOT wait for skipped lenses and SHALL NOT emit empty placeholder findings.

#### Scenario: Planner excludes a lens

- GIVEN a plan that contains only `bugs` and `best_practices`
- WHEN the graph runs
- THEN the other four lens nodes never execute and the reduced findings contain entries only from the two selected lenses