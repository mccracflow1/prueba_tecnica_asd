"""`prepare_diff` node — load the diff and chunk it.

Populates `AgentState` with:
- `diff_metadata` (from `GitPort.get_diff`)
- `file_changes`
- `chunks` (from `application.chunking.chunk_diff`)
- `warnings` (via the `operator.add` reducer)

If the diff is empty (zero files changed), emits a warning AND sets a
minimal `ReviewReport` into state so the synthesize node can short-circuit.
The synthesize node checks for an existing `report` key and skips rebuild
when one is already present (see `synthesize.py`).
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from git_diff_analyzer.application.chunking import chunk_diff
from git_diff_analyzer.application.graph.state import AgentState
from git_diff_analyzer.domain.entities.diff import DiffMetadata
from git_diff_analyzer.domain.entities.review_report import (
    ReviewReport,
    Severity,
    ToolMetadata,
)
from git_diff_analyzer.domain.ports.git_port import GitPort, GitPortError

# Re-exported via the graph nodes __init__ for convenience.
__all__ = ["make_prepare_diff_node"]

# Single-lens version string. The synthesize node copies this into the
# `ToolMetadata` it builds so all PR-3 reports stay self-identifying.
TOOL_VERSION: str = "0.1.0"


def _now_utc() -> datetime:
    """Return current UTC time as a tz-aware `datetime`."""
    return datetime.now(UTC)


def _execution_id() -> str:
    """Generate a fresh hex UUID for `ToolMetadata.execution_id`."""
    return uuid4().hex


def make_prepare_diff_node(
    git_port: GitPort,
) -> Callable[[AgentState], dict[str, Any]]:
    """Build the `prepare_diff` node bound to a `GitPort` instance.

    Args:
        git_port: Adapter that resolves `(repo, base, head)` into a parsed
            diff. Must satisfy the `GitPort` protocol.

    Returns:
        A LangGraph-compatible callable that takes the current `AgentState`
        and returns a partial update dict.
    """

    def prepare_diff(state: AgentState) -> dict[str, Any]:
        repo = state.get("repo")
        base = state.get("base")
        head = state.get("head")

        if not repo or not base or not head:
            # Malformed input — emit a warning and let synthesize bail.
            return {
                "warnings": [
                    "prepare_diff: missing one of repo/base/head in state",
                ],
                "diff_metadata": DiffMetadata(
                    repo=str(repo or ""),
                    base=str(base or ""),
                    head=str(head or ""),
                ),
                "file_changes": [],
                "chunks": [],
            }

        try:
            metadata, file_changes = git_port.get_diff(
                repo=Path(repo),
                base=base,
                head=head,
            )
        except GitPortError as exc:
            return {
                "warnings": [f"prepare_diff: GitPort failed: {exc}"],
                "diff_metadata": DiffMetadata(repo=repo, base=base, head=head),
                "file_changes": [],
                "chunks": [],
            }

        chunks = chunk_diff(file_changes)

        if not file_changes:
            # Empty diff — short-circuit with a stub `ReviewReport` so the
            # synthesize step has something to render. The warning is also
            # emitted so it shows up in the final report's `warnings[]`.
            empty_report = ReviewReport(
                tool=ToolMetadata(
                    version=TOOL_VERSION,
                    execution_id=_execution_id(),
                    started_at=_now_utc(),
                    finished_at=_now_utc(),
                ),
                diff_metadata=metadata,
                lenses=[],
                libraries=[],
                overall_severity=Severity.INFO,
                total_findings=0,
                execution_seconds=0.0,
                model_usage=[],
                warnings=["prepare_diff: empty diff — no files changed"],
            )
            return {
                "diff_metadata": metadata,
                "file_changes": [],
                "chunks": [],
                "warnings": ["prepare_diff: empty diff — no files changed"],
                "report": empty_report,
            }

        return {
            "diff_metadata": metadata,
            "file_changes": file_changes,
            "chunks": chunks,
        }

    return prepare_diff
