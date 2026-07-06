"""Unit tests for `MarkdownRenderer`.

Covers the behaviours from PR-6 task list + the
`openspec/specs/report-rendering/spec.md` "Markdown Sort and Structure"
requirement:

  - empty report → "No findings." in executive summary;
  - sort: severity ASC in `_SEV_ORDER` (CRITICAL→INFO), then confidence DESC,
    then `id` ASC for stability;
  - library entries sorted by `(ecosystem, name)`;
  - emoji rendered for each severity;
  - backtick code formatting preserved around file paths + library names;
  - `suggested_fix` rendered inside ```diff fence;
  - `evidence` rendered inside ``` fence (no language hint);
  - warnings list rendered with the warning emoji;
  - model usage table rendered only when non-empty.

We use regex spot-checks against the rendered Markdown — not a full Markdown
parser, which would be brittle and add a non-trivial dependency.
"""
from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from git_diff_analyzer.domain.entities.review_report import (
    DiffMetadata,
    Finding,
    FindingLocation,
    LensSection,
    LibraryRef,
    ModelUsage,
    ReviewReport,
    Severity,
    ToolMetadata,
)
from git_diff_analyzer.domain.ports.report_renderer import RenderFormat
from git_diff_analyzer.infrastructure.renderers.markdown_renderer import (
    MarkdownRenderer,
)

# ---------------------------------------------------------------------------
# Fixture builders
# ---------------------------------------------------------------------------


def _make_report(
    *,
    lenses: list[LensSection] | None = None,
    libraries: list[LibraryRef] | None = None,
    warnings: list[str] | None = None,
    model_usage: list[ModelUsage] | None = None,
    overall_severity: Severity = Severity.INFO,
    total_findings: int = 0,
) -> ReviewReport:
    """Build a `ReviewReport` with sensible defaults for the tests."""
    now = datetime(2026, 7, 6, 12, 0, 0, tzinfo=UTC)
    diff_metadata = DiffMetadata(
        repo="/tmp/repo",
        base="HEAD~1",
        head="HEAD",
        total_files=2,
        total_insertions=10,
        total_deletions=4,
    )
    tool = ToolMetadata(
        version="0.1.0",
        execution_id="exec-123",
        started_at=now,
        finished_at=now,
    )
    return ReviewReport(
        tool=tool,
        diff_metadata=diff_metadata,
        lenses=lenses or [],
        libraries=libraries or [],
        overall_severity=overall_severity,
        total_findings=total_findings,
        model_usage=model_usage or [],
        warnings=warnings or [],
    )


def _finding(
    *,
    id: str | None = None,
    lens: str = "bugs_and_defects",
    severity: Severity = Severity.MEDIUM,
    confidence: float = 0.8,
    title: str = "off-by-one loop bound",
    description: str = "iterates one past the end",
    rationale: str = "causes index error on the final element",
    file_path: str | None = "calculator.py",
    start_line: int | None = 2,
    end_line: int | None = None,
    suggested_fix: str | None = None,
    evidence: str | None = None,
) -> Finding:
    """Build a fully-populated `Finding` for the tests."""
    location = None
    if file_path is not None:
        location = FindingLocation(
            file_path=file_path,
            start_line=start_line,
            end_line=end_line,
        )
    return Finding(
        id=id or uuid4().hex,
        lens=lens,
        severity=severity,
        title=title,
        description=description,
        rationale=rationale,
        location=location,
        suggested_fix=suggested_fix,
        confidence=confidence,
        evidence=evidence,
    )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestMarkdownRendererBasic:
    """`MarkdownRenderer` satisfies the `ReportRenderer` protocol."""

    def test_format_is_markdown(self) -> None:
        renderer = MarkdownRenderer()
        assert renderer.format is RenderFormat.MARKDOWN

    def test_render_returns_str(self) -> None:
        renderer = MarkdownRenderer()
        report = _make_report()
        result = renderer.render(report)
        assert isinstance(result, str)
        assert len(result) > 0


class TestEmptyReport:
    """An empty `ReviewReport` renders to a valid Markdown document."""

    def test_empty_report_has_no_findings_executive_summary(self) -> None:
        renderer = MarkdownRenderer()
        report = _make_report()
        rendered = renderer.render(report)

        assert "## Executive summary" in rendered
        assert "No findings." in rendered

    def test_empty_report_has_no_lens_sections(self) -> None:
        renderer = MarkdownRenderer()
        report = _make_report()
        rendered = renderer.render(report)

        # The "Lens findings" heading is present, but no `###` subsections.
        assert "## Lens findings" in rendered
        assert "### `" not in rendered

    def test_empty_report_has_no_libraries_table(self) -> None:
        renderer = MarkdownRenderer()
        report = _make_report()
        rendered = renderer.render(report)

        assert "## Libraries under review" not in rendered

    def test_empty_report_has_no_warnings_section(self) -> None:
        renderer = MarkdownRenderer()
        report = _make_report()
        rendered = renderer.render(report)

        assert "## Warnings" not in rendered

    def test_empty_report_has_no_model_usage_section(self) -> None:
        renderer = MarkdownRenderer()
        report = _make_report()
        rendered = renderer.render(report)

        assert "## Model usage" not in rendered


class TestSortOrder:
    """Findings are sorted severity ASC then confidence DESC then id ASC."""

    def test_findings_sorted_severity_desc(self) -> None:
        """The spec scenario: high/0.50 before medium/0.95."""
        f_high = _finding(
            id="aaa", severity=Severity.HIGH, confidence=0.50, title="high finding",
        )
        f_med = _finding(
            id="bbb", severity=Severity.MEDIUM, confidence=0.95, title="medium finding",
        )
        # Pre-shuffle to ensure the renderer actually sorts (input order reversed).
        section = LensSection(
            lens="bugs_and_defects",
            summary="two findings",
            findings=[f_med, f_high],
        )
        report = _make_report(lenses=[section], total_findings=2)
        rendered = MarkdownRenderer().render(report)

        high_pos = rendered.find("high finding")
        med_pos = rendered.find("medium finding")
        assert high_pos >= 0 and med_pos >= 0
        assert high_pos < med_pos, "HIGH must appear before MEDIUM"

    def test_three_findings_sorted_severity_desc(self) -> None:
        f_crit = _finding(id="c1", severity=Severity.CRITICAL, confidence=0.9, title="crit")
        f_med = _finding(id="m1", severity=Severity.MEDIUM, confidence=0.9, title="med")
        f_info = _finding(id="i1", severity=Severity.INFO, confidence=0.9, title="info")
        section = LensSection(
            lens="bugs_and_defects",
            summary="three findings",
            findings=[f_info, f_med, f_crit],
        )
        report = _make_report(lenses=[section], total_findings=3)
        rendered = MarkdownRenderer().render(report)

        # The exact severity markers (emoji + uppercase name) appear in the
        # finding blocks; assert by title appearance order — first match wins
        # for each severity.
        idx_crit = rendered.find("crit")
        idx_med = rendered.find("med")
        idx_info = rendered.find("info")
        assert 0 <= idx_crit < idx_med < idx_info

    def test_same_severity_sorted_by_confidence_desc(self) -> None:
        f_low_conf = _finding(
            id="aaa", severity=Severity.MEDIUM, confidence=0.50, title="low_conf",
        )
        f_high_conf = _finding(
            id="bbb", severity=Severity.MEDIUM, confidence=0.95, title="high_conf",
        )
        section = LensSection(
            lens="bugs_and_defects",
            summary="same severity",
            findings=[f_low_conf, f_high_conf],
        )
        report = _make_report(lenses=[section], total_findings=2)
        rendered = MarkdownRenderer().render(report)

        idx_low = rendered.find("low_conf")
        idx_high = rendered.find("high_conf")
        assert 0 <= idx_high < idx_low, "Higher confidence must appear first"

    def test_tied_severity_and_confidence_sorted_by_id_asc(self) -> None:
        # Same severity + same confidence → deterministic by id ASC.
        f_zzz = _finding(id="zzz", severity=Severity.MEDIUM, confidence=0.9, title="f_zzz")
        f_aaa = _finding(id="aaa", severity=Severity.MEDIUM, confidence=0.9, title="f_aaa")
        section = LensSection(
            lens="bugs_and_defects",
            summary="tied",
            findings=[f_zzz, f_aaa],
        )
        report = _make_report(lenses=[section], total_findings=2)
        rendered = MarkdownRenderer().render(report)

        idx_aaa = rendered.find("f_aaa")
        idx_zzz = rendered.find("f_zzz")
        assert 0 <= idx_aaa < idx_zzz, "Lower id must appear first when severity+confidence tie"


class TestLibrariesTable:
    """`LibraryRef` entries render sorted by `(ecosystem, name)`."""

    def test_libraries_sorted_by_ecosystem_then_name(self) -> None:
        libs = [
            LibraryRef(
                ecosystem="npm", name="zzz-package", current_version="1.0.0",
                is_outdated=False, manifest_path="frontend/package.json",
            ),
            LibraryRef(
                ecosystem="npm", name="aaa-package", current_version="2.0.0",
                is_outdated=False, manifest_path="frontend/package.json",
            ),
            LibraryRef(
                ecosystem="cargo", name="serde", current_version="1.0",
                is_outdated=False, manifest_path="Cargo.toml",
            ),
        ]
        report = _make_report(libraries=libs)
        rendered = MarkdownRenderer().render(report)
        assert "## Libraries under review" in rendered

        idx_cargo = rendered.find("serde")
        idx_npm_aaa = rendered.find("aaa-package")
        idx_npm_zzz = rendered.find("zzz-package")
        assert 0 <= idx_cargo < idx_npm_aaa < idx_npm_zzz

    def test_libraries_table_has_outdated_marker(self) -> None:
        libs = [
            LibraryRef(
                ecosystem="pypi", name="requests", current_version="2.0.0",
                latest_version="2.31.0", is_outdated=True, is_eol=False,
                manifest_path="requirements.txt",
            ),
        ]
        report = _make_report(libraries=libs)
        rendered = MarkdownRenderer().render(report)
        assert "✅" in rendered  # outdated marker
        assert "`2.31.0`" in rendered


class TestMarkdownEmoji:
    """Each severity gets a distinct emoji in the rendered output."""

    def test_severity_emojis(self) -> None:
        findings = [
            _finding(id="1", severity=Severity.CRITICAL, title="c"),
            _finding(id="2", severity=Severity.HIGH, title="h"),
            _finding(id="3", severity=Severity.MEDIUM, title="m"),
            _finding(id="4", severity=Severity.LOW, title="l"),
            _finding(id="5", severity=Severity.INFO, title="i"),
        ]
        section = LensSection(
            lens="bugs_and_defects", summary="emojis", findings=findings,
        )
        report = _make_report(lenses=[section], total_findings=5)
        rendered = MarkdownRenderer().render(report)

        assert "🔴" in rendered  # CRITICAL
        assert "🟠" in rendered  # HIGH
        assert "🟡" in rendered  # MEDIUM
        assert "🔵" in rendered  # LOW
        assert "⚪" in rendered  # INFO


class TestMarkdownFormatting:
    """Code formatting + fences for evidence and suggested_fix."""

    def test_file_path_wrapped_in_backticks(self) -> None:
        f = _finding(
            file_path="src/calculator.py",
            start_line=2,
            severity=Severity.HIGH,
            title="path_format",
        )
        section = LensSection(lens="bugs_and_defects", summary="s", findings=[f])
        report = _make_report(lenses=[section], total_findings=1)
        rendered = MarkdownRenderer().render(report)

        # File path is rendered with backticks.
        assert "`src/calculator.py`" in rendered
        # Line range appears as ` line N`.
        assert "line 2" in rendered

    def test_evidence_rendered_in_plain_code_fence(self) -> None:
        f = _finding(
            evidence="for i in range(len(items) + 1):",
            severity=Severity.HIGH,
            title="evidence_fence",
        )
        section = LensSection(lens="bugs_and_defects", summary="s", findings=[f])
        report = _make_report(lenses=[section], total_findings=1)
        rendered = MarkdownRenderer().render(report)

        # An evidence block opens with a bare ``` (no language hint).
        # The evidence text appears inside that block.
        assert "```\nfor i in range(len(items) + 1):\n```" in rendered

    def test_suggested_fix_rendered_in_diff_code_fence(self) -> None:
        fix = "-for i in range(len(items) + 1):\n+for i in range(len(items)):"
        f = _finding(
            suggested_fix=fix,
            severity=Severity.HIGH,
            title="fix_fence",
        )
        section = LensSection(lens="bugs_and_defects", summary="s", findings=[f])
        report = _make_report(lenses=[section], total_findings=1)
        rendered = MarkdownRenderer().render(report)

        # Suggested fix lives inside a ```diff fence.
        assert "```diff\n" + fix + "\n```" in rendered

    def test_library_name_wrapped_in_backticks(self) -> None:
        libs = [
            LibraryRef(
                ecosystem="npm", name="left-pad", current_version="1.3.0",
                is_outdated=False, manifest_path="package.json",
            ),
        ]
        report = _make_report(libraries=libs)
        rendered = MarkdownRenderer().render(report)
        assert "`left-pad`" in rendered


class TestWarningsAndModelUsage:
    """Warnings and model-usage sections render conditionally."""

    def test_warnings_rendered_with_emoji(self) -> None:
        report = _make_report(
            warnings=["diff exceeds 5000 lines", "approaching token budget"],
        )
        rendered = MarkdownRenderer().render(report)

        assert "## Warnings" in rendered
        assert "⚠️ diff exceeds 5000 lines" in rendered
        assert "⚠️ approaching token budget" in rendered

    def test_model_usage_table_rendered_when_non_empty(self) -> None:
        report = _make_report(
            model_usage=[
                ModelUsage(
                    deployment="gpt-4o", prompt_tokens=100,
                    completion_tokens=50, latency_ms=420,
                ),
            ],
        )
        rendered = MarkdownRenderer().render(report)
        assert "## Model usage" in rendered
        assert "`gpt-4o`" in rendered
        assert "100" in rendered
        assert "420" in rendered


class TestMarkdownHeader:
    """The header surfaces execution ID + diff metadata."""

    def test_header_carries_metadata(self) -> None:
        report = _make_report()
        rendered = MarkdownRenderer().render(report)

        assert "# git-diff-analyzer review" in rendered
        assert "`exec-123`" in rendered
        assert "`HEAD~1` → `HEAD`" in rendered
        assert "**CRITICAL**" not in rendered  # INFO default; only upper-case form
        assert "**INFO**" in rendered

    def test_overall_severity_uppercased(self) -> None:
        report = _make_report(overall_severity=Severity.HIGH, total_findings=1)
        rendered = MarkdownRenderer().render(report)
        assert "**HIGH**" in rendered


class TestDeterminism:
    """Same input produces identical bytes across calls."""

    def test_same_input_same_output(self) -> None:
        section = LensSection(
            lens="bugs_and_defects",
            summary="s",
            findings=[
                _finding(id="abc", severity=Severity.HIGH, confidence=0.7, title="t"),
            ],
        )
        report = _make_report(lenses=[section], total_findings=1)
        renderer = MarkdownRenderer()
        first = renderer.render(report)
        second = renderer.render(report)
        assert first == second
