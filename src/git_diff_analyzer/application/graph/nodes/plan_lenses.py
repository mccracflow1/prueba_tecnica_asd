"""`plan_lenses` node — invoke the planner against the loaded diff.

Reads `state["file_changes"]` + `state["diff_metadata"]`, computes the
`DiffScope` via `compute_scope`, calls `plan_lenses(scope)`, and writes
the resulting `LensPlan` into `state["plan"]`.

Special cases:

- When `state["file_changes"]` is empty (no files changed between base and
  head) the planner still gets called but emits a TRIVIAL plan with no
  lenses and zero concurrency. A warning is also recorded so the report
  surfaces the cause to the user.
- When `state["diff_metadata"]` is missing (defensive — should never
  happen because `prepare_diff` always writes one) we synthesise an
  empty `DiffMetadata` from the input refs so the planner can still run.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from git_diff_analyzer.application.graph.state import AgentState
from git_diff_analyzer.application.planner import (
    DiffSize,
    LensPlan,
    compute_scope,
    plan_lenses,
)
from git_diff_analyzer.domain.entities.diff import DiffMetadata

# Re-exported via the graph nodes __init__ for convenience.
__all__ = ["make_plan_lenses_node"]


def make_plan_lenses_node() -> Callable[[AgentState], dict[str, Any]]:
    """Build the `plan_lenses` node.

    The node is parameterless — it has no I/O deps because the planner is
    pure-data logic.

    Returns:
        A LangGraph-compatible callable that takes `AgentState` and
        returns a partial update containing the computed `LensPlan` (and
        a warning when the diff was empty).
    """

    def plan_lenses_node(state: AgentState) -> dict[str, Any]:
        diff_metadata = state.get("diff_metadata")
        file_changes = state.get("file_changes") or []

        if not file_changes:
            # Empty diff — short-circuit to a no-op plan + a clear warning
            # so the synthesize node can render the empty report.
            empty_plan = LensPlan(
                size=DiffSize.TRIVIAL,
                lenses=(),
                chunks_per_lens=0,
                max_concurrency=0,
                parallel=False,
            )
            return {
                "plan": empty_plan,
                "warnings": ["plan_lenses: empty diff — no lenses will run"],
            }

        # Defensive: ensure we always have a DiffMetadata to feed the planner.
        if diff_metadata is None:
            diff_metadata = DiffMetadata(
                repo=str(state.get("repo") or ""),
                base=str(state.get("base") or ""),
                head=str(state.get("head") or ""),
            )

        scope = compute_scope(diff_metadata, file_changes)
        plan = plan_lenses(scope)
        return {"plan": plan}

    return plan_lenses_node
