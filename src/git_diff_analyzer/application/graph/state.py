"""TypedDict state for the LangGraph StateGraph (single-lens slice).

PR-3 ships the minimal state shape:
    prepare_diff -> lens_node -> synthesize

PR-4 will add `plan_lenses` + parallel fan-out via `Send` and a separate
`library_audit` node (PR-5).

The state is intentionally permissive (`total=False`) so nodes can return
partial updates — LangGraph merges them automatically. `Annotated[list[X],
operator.add]` is the fan-in reducer: every parallel writer appends and the
synthesize step sees the union.
"""
from __future__ import annotations

import operator
from typing import Annotated, TypedDict

from git_diff_analyzer.application.chunking import DiffChunk
from git_diff_analyzer.domain.entities.diff import DiffMetadata, FileChange
from git_diff_analyzer.domain.entities.lens import LensName
from git_diff_analyzer.domain.entities.review_report import (
    Finding,
    LensSection,
    ModelUsage,
    ReviewReport,
)


class AgentState(TypedDict, total=False):
    """Mutable graph state shared across nodes.

    Fields are grouped by which node populates them:

    - **input** — set by the caller before `invoke` (the CLI / use case).
    - **prepare_diff** — populated by the `prepare_diff` node.
    - **lens_node** — populated by the `lens_node` factory (PR-3: single
      lens only; PR-4: one slice per parallel worker).
    - **synthesize** — populated by the `synthesize` node.
    """

    # --- input ----------------------------------------------------------
    repo: str
    base: str
    head: str

    # --- prepare_diff ---------------------------------------------------
    diff_metadata: DiffMetadata
    file_changes: list[FileChange]
    chunks: list[DiffChunk]
    warnings: Annotated[list[str], operator.add]

    # --- lens_node (PR-3: single lens) ----------------------------------
    active_lens: LensName
    lens_summary: str
    lens_findings: Annotated[list[Finding], operator.add]
    lens_sections: Annotated[list[LensSection], operator.add]
    model_usage: Annotated[list[ModelUsage], operator.add]

    # --- synthesize -----------------------------------------------------
    report: ReviewReport


__all__ = ["AgentState"]
