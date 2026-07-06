"""ReviewReport aggregate + Finding / LensSection / LibraryRef value objects.

These Pydantic models are the source of truth for everything the orchestrator
produces. PR-3 ships the minimal slice (1 lens, no library audit). PR-5 will
add a separate `domain/entities/library.py` with ecosystem-specific helpers;
the `LibraryRef` here is intentionally the trimmed shape the renderer needs.

`DiffMetadata` lives in `domain/entities/diff.py` (PR-2); we re-import it
here so callers can build a `ReviewReport` without knowing the file split.

Domain rule: NO framework deps. Pydantic v2 only — keeps the hex boundary
intact (see `.importlinter` contract `no-llm-in-domain`).
"""
from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field

from git_diff_analyzer.domain.entities.diff import DiffMetadata


class Severity(StrEnum):
    """Finding severity — used for sort + SARIF level mapping."""

    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


# Severity rank used by the synthesize node to compute `overall_severity`.
# Higher rank = more severe. Default for an empty finding list is INFO.
_SEVERITY_RANK: dict[Severity, int] = {
    Severity.CRITICAL: 4,
    Severity.HIGH: 3,
    Severity.MEDIUM: 2,
    Severity.LOW: 1,
    Severity.INFO: 0,
}


def max_severity(severities: list[Severity]) -> Severity:
    """Return the most severe entry of `severities`, or INFO when empty.

    Args:
        severities: Candidate severities (possibly empty).

    Returns:
        The element of `severities` with the highest `_SEVERITY_RANK`,
        or `Severity.INFO` when the input is empty.
    """
    if not severities:
        return Severity.INFO
    return max(severities, key=lambda s: _SEVERITY_RANK[s])


class FindingLocation(BaseModel):
    """Best-effort pointer back to the diff hunk a finding came from."""

    file_path: str
    hunk_header: str | None = None
    start_line: int | None = None
    end_line: int | None = None


class Finding(BaseModel):
    """One issue surfaced by a lens.

    `id` is a deterministic UUID4-style hash of `(diff + lens + finding_text)`
    — assigned by the lens node (PR-3 placeholder is a fresh uuid4().hex; the
    real hashing lands when we have the diff text in the lens payload).
    """

    id: str = Field(description="Deterministic UUID4-style hash of (diff + lens + finding_text).")
    lens: str
    severity: Severity
    title: str = Field(max_length=120)
    description: str
    rationale: str
    location: FindingLocation | None = None
    suggested_fix: str | None = None
    confidence: float = Field(ge=0.0, le=1.0)
    evidence: str | None = None


class LensSection(BaseModel):
    """The findings produced by one lens, plus a 1-2 sentence summary."""

    lens: str
    summary: str
    findings: list[Finding] = Field(default_factory=list)
    skipped_reason: str | None = None


class LibraryRef(BaseModel):
    """One external library observed in a manifest.

    The full ecosystem-specific model lands in `domain/entities/library.py`
    (PR-5). The slim shape here is what the `ReviewReport` aggregator and the
    JSON renderer need.
    """

    ecosystem: str  # "npm" | "pypi" | "cargo" | "go" | "maven" | "nuget" | "rubygems"
    name: str
    current_version: str
    latest_version: str | None = None
    is_outdated: bool
    is_eol: bool = False
    advisory_ids: list[str] = Field(default_factory=list)
    manifest_path: str


class ModelUsage(BaseModel):
    """Token + latency accounting for a single LLM call."""

    deployment: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int = 0


class ToolMetadata(BaseModel):
    """Top-level tool identity baked into every `ReviewReport`."""

    name: Literal["git-diff-analyzer"] = "git-diff-analyzer"
    version: str
    execution_id: str
    started_at: datetime
    finished_at: datetime | None = None


class ReviewReport(BaseModel):
    """Aggregate output of a full review run.

    `schema_version` is locked to "1.0.0" so downstream consumers can branch
    on it. `overall_severity` is computed by the synthesize node; `INFO` is the
    safe default when no findings were produced.
    """

    schema_version: Literal["1.0.0"] = "1.0.0"
    tool: ToolMetadata
    diff_metadata: DiffMetadata
    lenses: list[LensSection] = Field(default_factory=list)
    libraries: list[LibraryRef] = Field(default_factory=list)
    overall_severity: Severity = Severity.INFO
    total_findings: int = 0
    execution_seconds: float = 0.0
    model_usage: list[ModelUsage] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


__all__ = [
    "DiffMetadata",
    "Finding",
    "FindingLocation",
    "LensSection",
    "LibraryRef",
    "ModelUsage",
    "ReviewReport",
    "Severity",
    "ToolMetadata",
    "max_severity",
]
