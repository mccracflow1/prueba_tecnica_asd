"""Unit tests for the PR-7 render step inside the `synthesize` node.

The synthesize node builds a `ReviewReport` and then writes one artefact
per configured renderer. Per-renderer failures MUST be isolated: a
raising renderer records its format in `render_failures` and a warning,
but never blocks the other renderers and never drops the report.
"""
from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from git_diff_analyzer.application.graph.nodes.synthesize import make_synthesize_node
from git_diff_analyzer.domain.entities.diff import DiffMetadata
from git_diff_analyzer.domain.entities.review_report import (
    ReviewReport,
    ToolMetadata,
)
from git_diff_analyzer.domain.ports.report_renderer import RenderFormat
from git_diff_analyzer.infrastructure.renderers.json_renderer import JsonRenderer
from git_diff_analyzer.infrastructure.renderers.markdown_renderer import MarkdownRenderer


def _report() -> ReviewReport:
    return ReviewReport(
        tool=ToolMetadata(
            version="0.1.0",
            execution_id="exec",
            started_at=datetime(2026, 1, 1, tzinfo=UTC),
            finished_at=datetime(2026, 1, 1, tzinfo=UTC),
        ),
        diff_metadata=DiffMetadata(repo="/tmp/r", base="a", head="b"),
    )


class _BoomRenderer:
    """Renderer whose `write` always raises."""

    def __init__(self, fmt: RenderFormat) -> None:
        self.format = fmt

    def render(self, report: ReviewReport) -> str:
        raise RuntimeError("kaboom")

    def write(self, report: ReviewReport, path: Path) -> None:
        raise RuntimeError("kaboom")


def test_synthesize_writes_all_configured_renderers(tmp_path: Path) -> None:
    node = make_synthesize_node(
        {RenderFormat.JSON: JsonRenderer(), RenderFormat.MARKDOWN: MarkdownRenderer()},
        tmp_path,
    )

    update = node({"report": _report()})

    assert (tmp_path / "report.json").exists()
    assert (tmp_path / "report.md").exists()
    assert "render_failures" not in update


def test_synthesize_isolates_a_failing_renderer(tmp_path: Path) -> None:
    node = make_synthesize_node(
        {
            RenderFormat.JSON: JsonRenderer(),
            RenderFormat.MARKDOWN: _BoomRenderer(RenderFormat.MARKDOWN),
        },
        tmp_path,
    )

    update = node({"report": _report()})

    # JSON still written; Markdown recorded as failed.
    assert (tmp_path / "report.json").exists()
    assert update["render_failures"] == [RenderFormat.MARKDOWN.value]
    assert any("markdown render failed" in w for w in update["warnings"])
    # The report is always emitted regardless of render failures.
    assert isinstance(update["report"], ReviewReport)


def test_synthesize_without_renderers_skips_rendering(tmp_path: Path) -> None:
    node = make_synthesize_node()  # no renderers, no output_dir

    update = node({"report": _report()})

    assert "render_failures" not in update
    assert list(tmp_path.iterdir()) == []
