# Report Rendering Specification

## Purpose

Renders the orchestrator's `ReviewReport` value object to Markdown, SARIF 2.1.0, and JSON. Defines the renderer protocol, sort order, schema compliance, and the empty-report contract so CI gates and humans consume a stable output regardless of which lens produced each finding.

## Requirements

### Requirement: Renderer Protocol

The system MUST ship three renderers — `MarkdownRenderer`, `SarifRenderer`, `JsonRenderer` — all implementing `render(report: ReviewReport) -> bytes`. The CLI SHALL select one (or `all`) via `--format`. Renderers MUST NOT mutate the input report. A renderer that receives a `ReviewReport` failing Pydantic validation SHALL raise `RenderInputError` and SHALL NOT attempt partial output.

#### Scenario: Empty ReviewReport renders to valid empty artefacts

- GIVEN a `ReviewReport` with zero findings
- WHEN each renderer runs
- THEN Markdown contains an "No issues found." section, SARIF is a valid `runs[].results=[]` array, JSON has `findings: []` — all three parse without error

#### Scenario: Invalid ReviewReport raises RenderInputError

- GIVEN a programmatic call to `SarifRenderer.render` with an object missing the required `findings` field
- WHEN the renderer runs
- THEN it raises `RenderInputError` naming the missing field and writes no output to disk

### Requirement: Markdown Sort and Structure

`MarkdownRenderer` SHALL produce a document containing (1) executive summary table sorted by `severity` DESC (`critical, high, medium, low, info`) then `confidence` DESC, (2) one section per finding with id, lens, severity, confidence, evidence pointer, message, and optional `suggested_fix` code block. Severity and confidence ordering SHALL be stable across runs.

#### Scenario: Findings ordered severity DESC then confidence DESC

- GIVEN a report containing one `high/0.50` and one `medium/0.95` finding
- WHEN Markdown is rendered
- THEN the `high` finding appears before the `medium` finding despite its lower confidence

#### Scenario: Suggested fix rendered as fenced code block

- GIVEN a finding with a non-empty `suggested_fix`
- WHEN Markdown is rendered
- THEN the fix appears in a fenced code block under the finding message

### Requirement: SARIF 2.1.0 Compliance

`SarifRenderer` MUST emit a SARIF document conforming to the official `sarif-schema-2.1.0` (`https://json.schemastore.org/sarif-2.1.0.json`). Each `Finding` SHALL become one SARIF `result`; `result.ruleId` SHALL equal `Finding.id` and `result.level` SHALL be derived from `Finding.severity` (`critical|high → error`, `medium → warning`, `low → note`, `info → none`).

#### Scenario: SARIF validates against the 2.1.0 schema

- GIVEN any non-empty `ReviewReport`
- WHEN `SarifRenderer` runs and the output is validated by the official SARIF 2.1.0 JSON schema
- THEN validation passes with zero errors

#### Scenario: ruleId matches Finding.id

- GIVEN a finding with `id="F-abc123"`
- WHEN SARIF is rendered
- THEN `runs[0].results[*].ruleId` contains exactly `"F-abc123"`

### Requirement: JSON Lossless Round-Trip

`JsonRenderer` SHALL serialise `ReviewReport` via Pydantic's `model_dump_json` and the deserialised document MUST equal the input (lossless). Datetimes SHALL render as ISO-8601 UTC.

#### Scenario: Pydantic round-trip preserves all fields

- GIVEN a fully populated `ReviewReport`
- WHEN JSON is rendered and parsed back via `ReviewReport.model_validate_json`
- THEN the re-parsed instance compares equal to the original on every field

#### Scenario: Datetimes are ISO-8601 UTC

- GIVEN a report with `generated_at=2026-01-15T10:30:00+00:00`
- WHEN JSON is rendered
- THEN the rendered string contains `2026-01-15T10:30:00Z`

### Requirement: Renderer Selection

The CLI MAY request `all`, which SHALL emit one file per renderer using canonical filenames: `report.md`, `results.sarif`, `report.json`. Each renderer MUST be invoked independently — failure of one SHALL NOT abort the others.

#### Scenario: --format all writes three files

- GIVEN CLI flag `--format all --output-dir ./out`
- WHEN rendering completes
- THEN exactly `./out/report.md`, `./out/results.sarif`, `./out/report.json` exist and each is non-empty (or the valid empty form)

#### Scenario: One renderer failure does not block the others

- GIVEN `MarkdownRenderer` raises during render
- WHEN the orchestrator finishes the format pipeline
- THEN `results.sarif` and `report.json` are still written and the Markdown failure is reported with non-zero exit (CLI-level, not render-level)