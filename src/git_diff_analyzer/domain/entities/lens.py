"""Lens specification data + the `LensOutput` structured-output schema.

Lens specs are deliberately framework-agnostic: they hold the system prompt,
the structured-output schema, and a human-readable summary. The graph
builder instantiates a `create_agent` per spec at runtime.

This module is the domain-level home for the lens contract. The actual
`langchain.agents.create_agent` invocation lives in `application/graph/nodes`
and the Azure client in `infrastructure/llm/`. Domain code never imports
langchain.
"""
from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field

from git_diff_analyzer.domain.entities.review_report import Finding


class LensName(StrEnum):
    """Closed set of lens identifiers.

    The spec (`openspec/specs/multi-lens-review/spec.md`) locks seven names:
    six LLM lenses + the non-LLM library-version audit. PR-3 ships only the
    `BUGS_AND_DEFECTS` entry; PR-4 will add the remaining five LLM lenses.
    """

    BEST_PRACTICES = "best_practices"
    IMPROVEMENTS = "improvements"
    FEATURE_IDENTIFICATION = "feature_identification"
    BUGS_AND_DEFECTS = "bugs_and_defects"
    MAINTAINABILITY_RISK = "maintainability_risk"
    FUTURE_PROBLEMS = "future_problems"
    LIBRARY_VERSION_AUDIT = "library_version_audit"


class LensOutput(BaseModel):
    """Structured output every lens MUST return.

    Wraps the findings list so `ProviderStrategy` (Azure's native structured
    output via `langchain_openai.AzureChatOpenAI.with_structured_output`)
    can enforce a stable envelope across all six lenses.

    The schema is intentionally minimal — `summary` for the per-lens narrative
    plus a `findings` list. `Finding` carries the rest of the fields.
    """

    summary: str = Field(description="1-2 sentence lens-level summary of the diff.")
    findings: list[Finding] = Field(default_factory=list)


class LensSpec(BaseModel):
    """Pure-data description of a single review lens.

    The graph builder consumes one `LensSpec` per lens node. Specs are stored
    as plain Pydantic models (no I/O, no framework deps) so they are easy to
    version, snapshot, and test independently of orchestration code.

    Attributes:
        name: Locked identifier (one of `LensName`).
        summary: Human-readable one-liner for logs / `--help`.
        system_prompt: System message sent to the LLM verbatim.
        output_schema: Pydantic model the LLM is asked to fill in. Always
            `LensOutput` in v1; the field exists so PR-4+ can introduce
            lens-specific schemas without breaking the constructor.
    """

    name: LensName
    summary: str
    system_prompt: str
    output_schema: type[BaseModel]  # always LensOutput for v1


__all__ = ["LensName", "LensOutput", "LensSpec"]
