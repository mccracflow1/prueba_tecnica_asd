# Design: Multi-Agent Git Diff Analyzer

## Technical Approach

- Hexagonal Python 3.12 pkg: `domain/` (entities + `Protocol` ports), `application/` (use cases + LangGraph + planner + lens specs), `infrastructure/` (adapters), `interfaces/cli.py` (typer).
- **LangGraph `StateGraph`**: `prepare_diff -> plan_lenses -> parallel fan-out (6 lens nodes) + library_audit -> synthesize -> render`. `Annotated[list[Finding], operator.add]` reducer; `max_concurrency` from plan.
- **Planner + lenses**: dynamic `DiffScope` heuristics; each code lens = `langchain.agents.create_agent` bound to `AzureChatOpenAI.with_structured_output(ProviderStrategy(LensOutput))`, `temperature=0`; `Finding.id` = SHA-256(diff+lens+text).
- **Library audit** + **CLI**: parsers -> `LibraryRef[]` -> live `osv.dev` via `httpx` + `tenacity` + 24 h TTL + offline fallback. typer (`analyze`, `init`, `version`) with `--fail-on` -> exit `0|1|2`; SARIF validated vs `sarif-schema-2.1.0`.
- **CI boundary**: `import-linter` bans `langchain*`, `langgraph*`, `langchain_openai`, `git`, `httpx`, `typer`, `tenacity` from `domain/**` + `application/ports.py` (Flag #1).

## Architecture Decisions

| Decision | Choice | Rationale |
|---|---|---|
| Parallelism | LangGraph static fan-out + `operator.add` | Fixed lenses; built-in `max_concurrency`+retry+tracing |
| Planner | Dynamic heuristics | Cost guard for trivial diffs |
| Output schema | Pydantic `ReviewReport` + SARIF sidecar | Lossless JSON+md+SARIF |
| Azure client | `AzureChatOpenAI` in `LLMGateway` | Hex boundary; `ProviderStrategy` GA |
| Git access | `subprocess` via `GitPort` | Zero extra dep; portable |
| Manifest parsing | Per-ecosystem adapters + registry | Unique semantics; stdlib 90% |
| Advisory source | Live `osv.dev` + 24 h TTL + offline | Free; air-gap OK |
| CLI framework | `typer` | Spec-mandated |
| Hex boundary | `import-linter` | Mechanical; zero runtime cost |
| Test runner | `pytest`+`pytest-asyncio`+`respx` | `respx` mocks `httpx` cleanly |
| Package mgr | `uv` (`uv tool install .`) | Lockfile+fast resolver |
| Determinism | `temperature=0`+hash+`--api-version` pin | Stable `Finding.id` |

## Data Flow

```
CLI -> AnalyzeDiffUseCase -> StateGraph
   prepare_diff -> [DiffSnapshot, FileChange[], Hunk[]]
        |
   plan_lenses  -> LensPlan{lenses, chunks_per_lens, max_concurrency}
        |
        +-- fan-out (parallel, max_concurrency=N) --+
        |                                          |
   lens_best_practices ... lens_future_problems    | library_audit
   (LLMGateway -> LensOutput -> list[Finding])     | (ManifestParserRegistry
        |                                          |  -> VersionAdvisoryPort
        +--------------------+---------------------+   -> osv.dev | offline)
                             v
                      synthesize (reduce + max severity)
                             v
                      render -> Markdown | Sarif | Json
                             v
              exit: 0 (>=1 format ok) | 1 (--fail-on) | 2 (env/all failed)
```

Adapters compile-time: `GitPort`, `LLMGateway`, `VersionAdvisoryPort`, `ManifestParserRegistry`, `ReportRenderer`.

## File Changes

| Path | Action |
|---|---|
| `pyproject.toml`, `uv.lock`, `.gitignore`, `.importlinter`, `.env.example` | Create |
| `domain/entities/*.py`, `domain/ports/*.py` | Create |
| `application/{use_cases/analyze_diff,planner,graph/*,lens_specs/*}.py` | Create |
| `infrastructure/{llm,git,manifests,advisories,renderers}/*.py` | Create |
| `interfaces/cli.py` | Create |
| `tests/{conftest,unit/*,integration/*,e2e/*,golden/*}` | Create |
| `scripts/setup_dev.sh`, `justfile` | Create |
| `README.md`, `docs/{architecture,lenses,usage}.md` | Create |
| `openspec/config.yaml` | Modify |
| `openspec/changes/.../{proposal,exploration}.md`, `openspec/specs/**` | Reference |

## Interfaces / Contracts

```python
class LLMGateway(Protocol):
    def complete(self, *, schema: type[BaseModel], system: str, user: str) -> BaseModel: ...
class GitPort(Protocol):
    def get_diff(self, *, repo: Path, base: str, head: str) -> list["FileChange"]: ...
class VersionAdvisoryPort(Protocol):
    def lookup(self, *, ecosystem: str, name: str, version: str) -> "AdvisoryResult": ...
class ManifestParserPort(Protocol):
    def matches(self, path: str) -> bool: ...
    def parse(self, *, path: Path, repo: Path, base: str, head: str) -> list["LibraryRef"]: ...

class Finding(BaseModel):
    id: str; lens: str; severity: Severity; confidence: float
    title: str; description: str; rationale: str
    location: FindingLocation | None; suggested_fix: str | None
    evidence: str | None; advisory_ids: list[str] = []
class LensSection(BaseModel):
    lens: str; summary: str; findings: list[Finding]
    skipped_reason: str | None = None
class LibraryRef(BaseModel):
    ecosystem: str; name: str; current_version: str
    latest_version: str | None; is_outdated: bool; is_eol: bool
    advisory_ids: list[str]; manifest_path: str
class ReviewReport(BaseModel):
    schema_version: Literal["1.0.0"]
    tool: ToolMetadata; diff_metadata: DiffMetadata
    lenses: list[LensSection]; libraries: list[LibraryRef]
    overall_severity: Severity; total_findings: int
    execution_seconds: float; model_usage: list[ModelUsage]
    warnings: list[str] = []

class AgentState(TypedDict, total=False):
    diff: "DiffSnapshot"; plan: "LensPlan"
    findings: Annotated[list[Finding], operator.add]
    libraries: list[LibraryRef]
    report: ReviewReport | None
    warnings: Annotated[list[str], operator.add]
class DiffScope(NamedTuple):
    files: int; total_changed_lines: int
    has_manifest_changes: bool
    primary_languages: list[str]
def plan_lenses(scope: DiffScope) -> "LensPlan": ...
```

## Testing Strategy

| Layer | What | Approach |
|---|---|---|
| Unit | Entity validation; `plan_lenses` 4 brackets + manifest trigger; per-ecosystem parsers | `pytest` + `parametrize` |
| Unit | Markdown sort; JSON round-trip; SARIF `jsonschema.validate` | Snapshot schema |
| Integration | Graph E2E with stub `LLMGateway`; `osv.dev` cache+retry+degrade; CLI exit 0/1/2 + `--fail-on` | `pytest-asyncio`, `respx`, `CliRunner` |
| E2E | Real Azure smoke | `GITDA_RUN_E2E=1`; skipped default |

## Migration / Rollout

No migration required (greenfield). Install: `uv tool install .` then `git-diff-analyzer init`. Dev setup: `just setup` (or `bash scripts/setup_dev.sh`).

## Open Questions

All flagged questions resolved inline above.

- **Flag #1** -> `.importlinter` contract; enforced by `scripts/setup_dev.sh`.
- **Flag #2** -> per-format failure isolated; exit `0` if >=1 renderer succeeded, `2` only when ALL failed; `--fail-on` runs after render.
- **Flag #3** -> `scripts/setup_dev.sh` installs pytest+pytest-asyncio+respx+ruff+mypy + import-linter; re-run `sdd-init` to flip `runner=pytest`, `strict_tdd=true`, `coverage_target=80`.