"""TypedDict state for the LangGraph StateGraph.

PR-3 ships the minimal state shape:
    prepare_diff -> lens_node -> synthesize

PR-4 adds `plan_lenses` + parallel fan-out of the 6 code lenses, wired
via static parallel edges (see `graph_builder.build_full_graph`). PR-5
will add the non-LLM `library_audit` branch.

The state is intentionally permissive (`total=False`) so nodes can return
partial updates — LangGraph merges them automatically. `Annotated[list[X],
operator.add]` is the fan-in reducer: every parallel writer appends and the
synthesize step sees the union.
"""
from __future__ import annotations

import operator
from pathlib import Path
from typing import Annotated, TypedDict

from git_diff_analyzer.application.chunking import DiffChunk
from git_diff_analyzer.application.planner import LensPlan
from git_diff_analyzer.domain.entities.diff import DiffMetadata, FileChange
from git_diff_analyzer.domain.entities.lens import LensName
from git_diff_analyzer.domain.entities.review_report import (
    Finding,
    LensSection,
    LibraryRef,
    ModelUsage,
    ReviewReport,
)


class AgentState(TypedDict, total=False):
    """Mutable graph state shared across nodes.

    Fields are grouped by which node populates them:

    - **input** — set by the caller before `invoke` (the CLI / use case).
    - **prepare_diff** — populated by the `prepare_diff` node.
    - **plan_lenses** — populated by the `plan_lenses` node (PR-4).
    - **lens_node** — populated by the `lens_node` factory (PR-3: single
      lens only; PR-4: one slice per parallel worker).
    - **synthesize** — populated by the `synthesize` node.
    """

    # --- input ----------------------------------------------------------
    repo: str
    base: str
    head: str

    # Optional destination directory for rendered artefacts (PR-7). When
    # unset, the synthesize node skips rendering. The synthesize node
    # factory also receives this via closure; the state field exists so
    # callers can introspect the value after `invoke`.
    output_dir: Path | None

    # --- prepare_diff ---------------------------------------------------
    diff_metadata: DiffMetadata
    file_changes: list[FileChange]
    chunks: list[DiffChunk]
    warnings: Annotated[list[str], operator.add]

    # --- plan_lenses (PR-4) ---------------------------------------------
    plan: LensPlan

    # --- lens_node (PR-3: single lens; PR-4: parallel workers) ---------
    active_lens: LensName
    lens_summary: str
    lens_findings: Annotated[list[Finding], operator.add]
    lens_sections: Annotated[list[LensSection], operator.add]
    model_usage: Annotated[list[ModelUsage], operator.add]

    # --- library_audit (PR-5) -------------------------------------------
    # The library audit node writes a single list of `LibraryRef`
    # entries. Annotated with `operator.add` so the field behaves the
    # same way as the lens accumulators (LangGraph requires explicit
    # reducer annotation for list-typed fields; otherwise the value
    # is silently dropped).
    libraries: Annotated[list[LibraryRef], operator.add]

    # --- synthesize -----------------------------------------------------
    report: ReviewReport

    # --- render (PR-7) --------------------------------------------------
    # One entry per renderer that raised during `synthesize`'s render step.
    # Each entry is the failing `RenderFormat.value` string. The CLI reads
    # this to compute the exit code: exit 2 only when EVERY renderer failed.
    render_failures: Annotated[list[str], operator.add]


__all__ = ["AgentState"]
