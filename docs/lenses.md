# Review lenses

Each lens is an independent reviewer with a fixed system prompt. The six code lenses are
LLM-backed (`AzureChatOpenAI`, `temperature=0`); the library-version audit is deterministic
(no LLM). Every lens emits a `LensSection` (`summary` + `findings[]`), and each `Finding`
carries `severity`, `confidence` (0.0–1.0), optional `location`, optional `evidence`, and
optional `suggested_fix`.

Severities are ordered `info < low < medium < high < critical`. The `synthesize` node folds
every section's findings into `ReviewReport.overall_severity` (the maximum).

## The 7 lenses

### 1. `best_practices`
Flags violations of language idioms, naming, and style conventions in the changed code.
Typical severity: `info`–`medium`. Emits `suggested_fix` when the idiomatic form is
obvious. Returns `"No best-practice issues detected."` when clean.

### 2. `improvements`
Proposes concrete refactors that raise clarity or reduce complexity without changing
behaviour. Typical severity: `info`–`medium`. Emits `suggested_fix`. Returns
`"No improvements suggested."` when clean.

### 3. `feature_identification`
Summarises the new functionality the diff introduces (useful for PR descriptions and
changelogs). Typical severity: `info`. Rarely emits `suggested_fix`. Returns
`"No new features introduced."` when the diff is a pure refactor/fix.

### 4. `bugs_and_defects`
Hunts for correctness bugs: off-by-one, null/None handling, swallowed exceptions, race
conditions, resource leaks. Typical severity: `medium`–`critical`. Emits `evidence`
(the offending snippet) and `suggested_fix`. Returns `"No defects detected."` when clean.

### 5. `maintainability_risk`
Measures long-term maintainability: excessive complexity, duplication, tight coupling,
missing abstractions. Typical severity: `low`–`high`. Emits `suggested_fix` where a
structural change helps. Returns `"No maintainability risks detected."` when clean.

### 6. `future_problems`
Takes a ~6-month horizon: deprecations, scaling cliffs, brittle assumptions, tech-debt that
will bite later. Typical severity: `low`–`high`. Returns
`"No forward-looking risks detected."` when clean.

### 7. `library_version_audit` (non-LLM)
Parses changed manifests, resolves each dependency, and queries `osv.dev` (or an offline
snapshot) for advisories / EOL / outdated status. One `Finding` per vulnerable or EOL
library. Vulnerable dependencies are emitted at `high`. Only runs when the diff touches a
recognised manifest.

## Summary table

| Lens | Typical severity range | `suggested_fix`? | `evidence`? | Skip rule |
| --- | --- | --- | --- | --- |
| `best_practices` | info–medium | yes | sometimes | trivial diff tier |
| `improvements` | info–medium | yes | sometimes | trivial diff tier |
| `feature_identification` | info | rarely | sometimes | trivial diff tier |
| `bugs_and_defects` | medium–critical | yes | yes | never (always runs) |
| `maintainability_risk` | low–high | yes | sometimes | trivial diff tier |
| `future_problems` | low–high | sometimes | sometimes | trivial diff tier |
| `library_version_audit` | high (advisory/EOL) | yes | yes | no manifest changed |

## Planner skip rules

`application/planner.py` maps `DiffScope` (files, changed lines, manifest presence) to a
`LensPlan`:

- **Trivial** (≤ 5 lines, 1 file): only `bugs_and_defects` + `best_practices` run.
- **Small** (≤ 100 lines): all 6 code lenses, 1 chunk per lens.
- **Medium** (≤ 1000 lines): all 6 code lenses, up to 4 chunks per lens.
- **Large** (> 1000 lines or > 10 files): all 6 code lenses, up to 8 chunks per lens.
- **Manifest changed**: `library_version_audit` runs regardless of size.

Lenses that ran but found nothing appear with `summary="No findings."`; lenses excluded by
the plan appear with a `skipped_reason`.
