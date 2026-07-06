"""Unit tests for `JsonRenderer`.

Covers the four behaviours from the PR-3 task list:
  - empty report renders to a valid JSON document with zero findings;
  - populated report renders losslessly (Pydantic round-trip);
  - special characters in `title` / `evidence` are escaped properly;
  - output is deterministic (same input → identical bytes across calls).

The renderer delegates entirely to Pydantic's `model_dump_json`, so these
tests are intentionally narrow — the lossless contract is enforced by
`tests/integration/test_single_lens_pipeline.py::test_json_roundtrip_lossless`
end-to-end.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from pydantic import TypeAdapter

from git_diff_analyzer.domain.entities.review_report import (
    DiffMetadata,
    Finding,
    FindingLocation,
    LensSection,
    ReviewReport,
    Severity,
    ToolMetadata,
)
from git_diff_analyzer.domain.ports.report_renderer import RenderFormat
from git_diff_analyzer.infrastructure.renderers.json_renderer import (
    JsonRenderer,
    render_to_dict,
)


def _make_report(*, with_finding: bool = True) -> ReviewReport:
    """Build a fully-populated `ReviewReport` for the tests."""
    now = datetime(2026, 7, 6, 12, 0, 0, tzinfo=UTC)
    diff_metadata = DiffMetadata(
        repo="/tmp/repo",
        base="HEAD~1",
        head="HEAD",
        total_files=1,
        total_insertions=1,
        total_deletions=0,
    )
    tool = ToolMetadata(
        version="0.1.0",
        execution_id="abc123",
        started_at=now,
        finished_at=now,
    )
    if not with_finding:
        return ReviewReport(
            tool=tool,
            diff_metadata=diff_metadata,
            lenses=[],
            overall_severity=Severity.INFO,
            total_findings=0,
        )
    finding = Finding(
        id=uuid4().hex,
        lens="bugs_and_defects",
        severity=Severity.HIGH,
        title="off-by-one loop bound",
        description="iterates one past the end",
        rationale="causes index error on the final element",
        location=FindingLocation(file_path="calculator.py", start_line=2),
        suggested_fix="use range(len(items)) instead",
        confidence=0.85,
        evidence="for i in range(len(items) + 1):",
    )
    section = LensSection(
        lens="bugs_and_defects",
        summary="Detected off-by-one bug.",
        findings=[finding],
    )
    return ReviewReport(
        tool=tool,
        diff_metadata=diff_metadata,
        lenses=[section],
        overall_severity=Severity.HIGH,
        total_findings=1,
        model_usage=[],
        warnings=[],
    )


class TestJsonRendererBasic:
    """`JsonRenderer` satisfies the `ReportRenderer` protocol."""

    def test_format_is_json(self) -> None:
        renderer = JsonRenderer()
        assert renderer.format is RenderFormat.JSON

    def test_render_returns_str(self) -> None:
        renderer = JsonRenderer()
        report = _make_report()
        result = renderer.render(report)
        assert isinstance(result, str)
        assert result.endswith("\n")  # POSIX-friendly trailing newline

    def test_render_to_dict_helper(self) -> None:
        report = _make_report()
        d = render_to_dict(report)
        assert isinstance(d, dict)
        assert d["schema_version"] == "1.0.0"
        assert d["total_findings"] == 1


class TestEmptyReport:
    """An empty `ReviewReport` renders to a valid JSON document."""

    def test_empty_report_renders_valid_json(self) -> None:
        renderer = JsonRenderer()
        report = _make_report(with_finding=False)
        rendered = renderer.render(report)

        parsed = json.loads(rendered)
        assert parsed["lenses"] == []
        assert parsed["total_findings"] == 0
        assert parsed["overall_severity"] == "info"

    def test_empty_report_round_trips_via_pydantic(self) -> None:
        renderer = JsonRenderer()
        report = _make_report(with_finding=False)
        rendered = renderer.render(report)
        adapter = TypeAdapter(ReviewReport)
        reparsed = adapter.validate_json(rendered)
        assert reparsed == report


class TestPopulatedReport:
    """A populated `ReviewReport` renders losslessly."""

    def test_populated_report_round_trips_via_pydantic(self) -> None:
        renderer = JsonRenderer()
        report = _make_report()
        rendered = renderer.render(report)

        adapter = TypeAdapter(ReviewReport)
        reparsed = adapter.validate_json(rendered)
        assert reparsed == report

    def test_populated_report_carries_finding(self) -> None:
        renderer = JsonRenderer()
        report = _make_report()
        rendered = renderer.render(report)
        parsed = json.loads(rendered)

        assert len(parsed["lenses"]) == 1
        assert parsed["lenses"][0]["lens"] == "bugs_and_defects"
        assert len(parsed["lenses"][0]["findings"]) == 1
        finding = parsed["lenses"][0]["findings"][0]
        assert finding["severity"] == "high"
        assert finding["confidence"] == 0.85

    def test_datetime_is_iso_8601(self) -> None:
        """The spec requires datetimes to render as ISO-8601 UTC."""
        renderer = JsonRenderer()
        report = _make_report()
        rendered = renderer.render(report)
        # Pydantic emits ISO-8601 with `Z` suffix for UTC datetimes.
        # The spec example (`openspec/specs/report-rendering/spec.md`) uses
        # `2026-01-15T10:30:00Z` so we assert the same form.
        assert "2026-07-06T12:00:00Z" in rendered


class TestSpecialCharacters:
    """Special characters in fields are JSON-escaped properly."""

    def test_quotes_in_title_escaped(self) -> None:
        renderer = JsonRenderer()
        now = datetime(2026, 7, 6, tzinfo=UTC)
        finding = Finding(
            id=uuid4().hex,
            lens="bugs_and_defects",
            severity=Severity.INFO,
            title='bug with "double" quotes',
            description="description",
            rationale="rationale",
            confidence=0.5,
        )
        section = LensSection(lens="bugs_and_defects", summary="s", findings=[finding])
        report = ReviewReport(
            tool=ToolMetadata(version="0.1.0", execution_id="x", started_at=now),
            diff_metadata=DiffMetadata(repo="/x", base="a", head="b"),
            lenses=[section],
            total_findings=1,
        )
        rendered = renderer.render(report)
        parsed = json.loads(rendered)
        assert parsed["lenses"][0]["findings"][0]["title"] == 'bug with "double" quotes'

    def test_backslashes_in_evidence_escaped(self) -> None:
        renderer = JsonRenderer()
        now = datetime(2026, 7, 6, tzinfo=UTC)
        finding = Finding(
            id=uuid4().hex,
            lens="bugs_and_defects",
            severity=Severity.INFO,
            title="backslash bug",
            description="description",
            rationale="rationale",
            confidence=0.5,
            evidence=r"C:\path\to\file\with\newlines\nand\ttabs",
        )
        section = LensSection(lens="bugs_and_defects", summary="s", findings=[finding])
        report = ReviewReport(
            tool=ToolMetadata(version="0.1.0", execution_id="x", started_at=now),
            diff_metadata=DiffMetadata(repo="/x", base="a", head="b"),
            lenses=[section],
            total_findings=1,
        )
        rendered = renderer.render(report)
        parsed = json.loads(rendered)
        assert (
            parsed["lenses"][0]["findings"][0]["evidence"]
            == r"C:\path\to\file\with\newlines\nand\ttabs"
        )

    def test_unicode_in_title_preserved(self) -> None:
        renderer = JsonRenderer()
        now = datetime(2026, 7, 6, tzinfo=UTC)
        finding = Finding(
            id=uuid4().hex,
            lens="bugs_and_defects",
            severity=Severity.INFO,
            title="café 测试 🔥",
            description="description",
            rationale="rationale",
            confidence=0.5,
        )
        section = LensSection(lens="bugs_and_defects", summary="s", findings=[finding])
        report = ReviewReport(
            tool=ToolMetadata(version="0.1.0", execution_id="x", started_at=now),
            diff_metadata=DiffMetadata(repo="/x", base="a", head="b"),
            lenses=[section],
            total_findings=1,
        )
        rendered = renderer.render(report)
        # The renderer emits UTF-8 (Pydantic's default), so non-ASCII is
        # either preserved as literal characters (preferred) or escaped
        # to \uXXXX — both forms are valid JSON.
        parsed = json.loads(rendered)
        assert parsed["lenses"][0]["findings"][0]["title"] == "café 测试 🔥"


class TestDeterministicOutput:
    """`JsonRenderer` produces stable output for the same input."""

    def test_same_input_same_output(self) -> None:
        renderer = JsonRenderer()
        report = _make_report()
        first = renderer.render(report)
        second = renderer.render(report)
        assert first == second

    def test_write_to_disk_writes_rendered_string(self, tmp_path: Path) -> None:
        renderer = JsonRenderer()
        report = _make_report()
        target = tmp_path / "report.json"
        renderer.write(report, target)
        content = target.read_text(encoding="utf-8")
        assert content == renderer.render(report)


class TestJsonRendererSanity:
    """Sanity checks that the happy path is wired correctly."""

    def test_render_does_not_raise_on_valid_report(self) -> None:
        """Sanity: a valid report never triggers RenderError."""
        renderer = JsonRenderer()
        report = _make_report()
        # Should not raise.
        renderer.render(report)
