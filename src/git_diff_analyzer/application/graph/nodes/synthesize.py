"""`synthesize` node — merge per-lens output into a single `ReviewReport`.

PR-3 ships a single lens, so the merge is trivial: take whatever the
`lens_node` accumulated and wrap it in `ReviewReport` along with the
diff metadata and tool identity.

PR-4 changes the merge shape: when the full graph runs multiple lenses,
each one emits one `LensSection` via the `lens_sections` reducer. The
synthesize node iterates over `state["plan"].lenses` to build one section
per planned lens — lenses that ran but produced no findings still get a
section with `summary="No findings."` and `skipped_reason=None`. Lenses
that did NOT run (because the plan excluded them, or because the diff was
empty) get a section with `skipped_reason`.

PR-5 reads `state["libraries"]` (written by the library_audit node)
and folds the entries into the `ReviewReport.libraries` field. The
advisory adapter has already attached `advisory_ids` / `is_eol` /
`is_outdated` / `latest_version` to each entry by the time it reaches
synthesize, so no further enrichment is needed here.

Computes:
- `overall_severity = max(finding.severity for finding in lens_findings, default=INFO)`
- `total_findings = sum(len(section.findings) for section in lenses)`
- `finished_at` is set to "now" so PR-4+ can use `execution_seconds = finished - started`.

Short-circuits when `state["report"]` is already set (the `prepare_diff`
empty-diff branch sets a stub report so we don't waste time here).
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from git_diff_analyzer.application.graph.nodes.prepare_diff import TOOL_VERSION
from git_diff_analyzer.application.graph.state import AgentState
from git_diff_analyzer.application.planner import LensPlan
from git_diff_analyzer.domain.entities.lens import LensName
from git_diff_analyzer.domain.entities.review_report import (
    LensSection,
    LibraryRef,
    ReviewReport,
    ToolMetadata,
    max_severity,
)
from git_diff_analyzer.domain.ports.report_renderer import (
    CANONICAL_FILENAME,
    RenderFormat,
    ReportRenderer,
)

# Lenses that are NOT part of the planner's plan but always run when
# the graph is invoked. PR-5 adds `library_version_audit` (the only
# non-LLM lens); future PRs that introduce additional always-on
# lenses can extend this tuple.
_ALWAYS_ON_LENSES: tuple[LensName, ...] = (LensName.LIBRARY_VERSION_AUDIT,)

# Re-exported via the graph nodes __init__ for convenience.
__all__ = ["make_synthesize_node"]


def make_synthesize_node(
    renderers: dict[RenderFormat, ReportRenderer] | None = None,
    output_dir: Path | None = None,
) -> Callable[[AgentState], dict[str, Any]]:
    """Build the `synthesize` node.

    The node reads everything it needs from `state`, then (PR-7) renders
    the assembled `ReviewReport` to disk with each configured renderer.

    Rendering is isolated per renderer: if one renderer raises, its
    format identifier is recorded in `render_failures` and a human-readable
    entry is appended to `warnings`, but the remaining renderers still run
    and the `report` is always emitted. This satisfies the
    `report-rendering` spec's "One renderer failure does not block the
    others" scenario. The CLI turns the accumulated `render_failures` into
    the process exit code (exit 2 only when EVERY renderer failed).

    Args:
        renderers: Mapping of `RenderFormat` to its `ReportRenderer`. When
            `None` or empty (e.g. the PR-3 single-lens slice) the render
            step is skipped entirely.
        output_dir: Directory the artefacts are written to. Created if it
            does not exist. When `None` the render step is skipped.

    Returns:
        A LangGraph-compatible callable that takes `AgentState` and returns
        the partial update containing the assembled `ReviewReport` plus any
        `render_failures` / `warnings`.
    """
    active_renderers: dict[RenderFormat, ReportRenderer] = renderers or {}

    def synthesize(state: AgentState) -> dict[str, Any]:
        existing = state.get("report")
        if existing is not None:
            # `prepare_diff` short-circuited an empty diff. Preserve its
            # `ToolMetadata` (already has execution_id + started_at) and
            # stamp `finished_at` so downstream consumers see a valid window.
            finished_report = existing.model_copy(
                update={"finished_at": _now_utc()},
            )
            return _with_render(finished_report)

        diff_metadata = state.get("diff_metadata")
        if diff_metadata is None:
            # Should never happen — `prepare_diff` always writes one — but
            # defend in depth so we surface a clear warning instead of a
            # Pydantic ValidationError.
            return {
                "warnings": [
                    "synthesize: missing diff_metadata; cannot build report",
                ],
            }

        plan: LensPlan | None = state.get("plan")
        sections_by_lens: dict[str, LensSection] = {
            section.lens: section for section in (state.get("lens_sections") or [])
        }
        usages = list(state.get("model_usage") or [])
        warnings = list(state.get("warnings") or [])
        libraries: list[LibraryRef] = list(state.get("libraries") or [])

        if plan is not None:
            # PR-4 + PR-5: iterate the plan AND the always-on lenses
            # (currently `library_version_audit`) to build the sections.
            # The library audit is independent of the planner per the
            # `diff-analysis-orchestration` spec: it always runs when
            # manifests are in the diff, regardless of which LLM
            # lenses the planner selected.
            planned_names = list(plan.lenses)
            # Always-on lenses come *after* the planned ones so the
            # section order is "planned → library audit".
            for always_on in _ALWAYS_ON_LENSES:
                if always_on not in planned_names:
                    planned_names.append(always_on)
            sections = [_build_section(name, sections_by_lens) for name in planned_names]
        else:
            # Legacy PR-3 path (or full graph invoked without planning).
            # Preserve every section that the lens workers emitted, in
            # the order they were appended.
            sections = list(sections_by_lens.values())

        findings = [finding for section in sections for finding in section.findings]
        overall_severity = max_severity([f.severity for f in findings])

        report = ReviewReport(
            schema_version="1.0.0",
            tool=ToolMetadata(
                version=TOOL_VERSION,
                execution_id=uuid4().hex,
                started_at=_now_utc(),
                finished_at=_now_utc(),
            ),
            diff_metadata=diff_metadata,
            lenses=sections,
            libraries=libraries,
            overall_severity=overall_severity,
            total_findings=len(findings),
            execution_seconds=0.0,
            model_usage=usages,
            warnings=warnings,
        )

        return _with_render(report)

    def _with_render(report: ReviewReport) -> dict[str, Any]:
        """Attach the render step's outcome to the `report` state update."""
        update: dict[str, Any] = {"report": report}
        failures, messages = _render_report(report, active_renderers, output_dir)
        if failures:
            update["render_failures"] = failures
        if messages:
            update["warnings"] = messages
        return update

    return synthesize


def _render_report(
    report: ReviewReport,
    renderers: dict[RenderFormat, ReportRenderer],
    output_dir: Path | None,
) -> tuple[list[str], list[str]]:
    """Render `report` with every renderer, isolating per-renderer failures.

    Args:
        report: The assembled report to serialise.
        renderers: Mapping of format to renderer. Empty → no-op.
        output_dir: Destination directory. `None` → no-op.

    Returns:
        A `(render_failures, warning_messages)` pair. `render_failures`
        holds the `RenderFormat.value` of each renderer that raised;
        `warning_messages` holds the matching human-readable strings.
    """
    if not renderers or output_dir is None:
        return [], []

    failures: list[str] = []
    messages: list[str] = []
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        # Cannot create the output directory → every renderer fails.
        for fmt in renderers:
            failures.append(fmt.value)
            messages.append(f"{fmt.value} render failed: {exc}")
        return failures, messages

    for fmt, renderer in renderers.items():
        target = output_dir / CANONICAL_FILENAME[fmt]
        try:
            renderer.write(report, target)
        except Exception as exc:
            failures.append(fmt.value)
            messages.append(f"{fmt.value} render failed: {exc}")
    return failures, messages


def _build_section(
    name: LensName,
    sections_by_lens: dict[str, LensSection],
) -> LensSection:
    """Return the lens section for `name`, filling in a default if absent.

    Args:
        name: The lens name the plan decided to run.
        sections_by_lens: Sections accumulated by lens workers, keyed by
            the `lens` string identifier.

    Returns:
        A `LensSection`. When the worker produced one we return it as-is;
        otherwise we synthesise an empty section with
        `summary="No findings."` and `skipped_reason=None` so every planned
        lens is visible in the final report.
    """
    existing = sections_by_lens.get(name.value)
    if existing is not None:
        return existing
    return LensSection(
        lens=name.value,
        summary="No findings.",
        findings=[],
        skipped_reason=None,
    )


def _now_utc() -> datetime:
    """Return current UTC time as a tz-aware `datetime`."""
    return datetime.now(UTC)
