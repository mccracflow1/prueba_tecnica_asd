"""Unit tests for `SarifRenderer`.

Covers the behaviours from PR-6 task list + the
`openspec/specs/report-rendering/spec.md` "SARIF 2.1.0 Compliance"
requirement:

  - schema version is exactly "2.1.0";
  - severity mapping: CRITICAL/HIGH → "error", MEDIUM → "warning",
    LOW → "note", INFO → "none";
  - `Finding.id` ↔ SARIF `result.ruleId` is exact;
  - `Finding.location.file_path` ↔ SARIF
    `locations[].physicalLocation.artifactLocation.uri`;
  - `start_line`/`end_line` ↔ SARIF `region.startLine`/`endLine`;
  - each unique finding id gets exactly one `tool.driver.rules[]` entry;
  - `properties.lens` carries the lens name; `properties.confidence` matches
    `Finding.confidence`;
  - `properties.libraries` and `properties.warnings` carry report-level data;
  - empty report → `runs[0].results == []`;
  - SARIF JSON parses cleanly via `json.loads`.

Schema validation (the bigger contract) lives in
`test_sarif_validation.py`. These tests focus on the per-finding mapping
that's specific to our domain model.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from uuid import uuid4

from git_diff_analyzer.domain.entities.review_report import (
    DiffMetadata,
    Finding,
    FindingLocation,
    LensSection,
    LibraryRef,
    ReviewReport,
    Severity,
    ToolMetadata,
)
from git_diff_analyzer.domain.ports.report_renderer import RenderFormat
from git_diff_analyzer.infrastructure.renderers.sarif_renderer import SarifRenderer

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _make_report(
    *,
    lenses: list[LensSection] | None = None,
    libraries: list[LibraryRef] | None = None,
    warnings: list[str] | None = None,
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
        overall_severity=Severity.INFO,
        total_findings=sum(len(s.findings) for s in (lenses or [])),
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


class TestSarifRendererBasic:
    """`SarifRenderer` satisfies the `ReportRenderer` protocol."""

    def test_format_is_sarif(self) -> None:
        renderer = SarifRenderer()
        assert renderer.format is RenderFormat.SARIF

    def test_render_returns_str(self) -> None:
        renderer = SarifRenderer()
        report = _make_report()
        result = renderer.render(report)
        assert isinstance(result, str)
        parsed = json.loads(result)  # must round-trip through stdlib JSON
        assert isinstance(parsed, dict)

    def test_render_parses_as_json(self) -> None:
        """The renderer must produce valid JSON (SARIF is JSON)."""
        f = _finding(severity=Severity.HIGH, title="t")
        section = LensSection(lens="bugs_and_defects", summary="s", findings=[f])
        report = _make_report(lenses=[section])
        rendered = SarifRenderer().render(report)
        # Round-trip via stdlib `json.loads` (not Pydantic).
        parsed = json.loads(rendered)
        assert isinstance(parsed, dict)
        assert "runs" in parsed


class TestSchemaVersion:
    """The SARIF version is exactly '2.1.0'."""

    def test_schema_version_is_210(self) -> None:
        renderer = SarifRenderer()
        report = _make_report()
        parsed = json.loads(renderer.render(report))
        assert parsed["version"] == "2.1.0"

    def test_schema_uri_present(self) -> None:
        """The OASIS SARIF 2.1.0 schema URI is emitted for self-description."""
        renderer = SarifRenderer()
        parsed = json.loads(renderer.render(_make_report()))
        assert "$schema" in parsed
        assert parsed["$schema"].startswith("https://docs.oasis-open.org/sarif/sarif/v2.1.0/")


class TestSeverityMapping:
    """Severity → SARIF `level` mapping is exact per the spec."""

    @staticmethod
    def _find_result_for(parsed: dict[str, object], finding_id: str) -> dict[str, object]:
        """Return the SARIF result whose `ruleId` matches `finding_id`."""
        runs = parsed["runs"]
        assert isinstance(runs, list) and runs, "SARIF runs[0] must be a non-empty list"
        results = runs[0]["results"]
        assert isinstance(results, list), "runs[0].results must be a list"
        for result in results:
            assert isinstance(result, dict)
            if result["ruleId"] == finding_id:
                return result
        raise AssertionError(f"no SARIF result with ruleId={finding_id!r}")

    def test_critical_maps_to_error(self) -> None:
        f = _finding(id="F-CRIT", severity=Severity.CRITICAL, title="c")
        section = LensSection(lens="bugs_and_defects", summary="s", findings=[f])
        report = _make_report(lenses=[section])
        parsed = json.loads(SarifRenderer().render(report))
        assert self._find_result_for(parsed, "F-CRIT")["level"] == "error"

    def test_high_maps_to_error(self) -> None:
        f = _finding(id="F-HIGH", severity=Severity.HIGH, title="h")
        section = LensSection(lens="bugs_and_defects", summary="s", findings=[f])
        report = _make_report(lenses=[section])
        parsed = json.loads(SarifRenderer().render(report))
        assert self._find_result_for(parsed, "F-HIGH")["level"] == "error"

    def test_medium_maps_to_warning(self) -> None:
        f = _finding(id="F-MED", severity=Severity.MEDIUM, title="m")
        section = LensSection(lens="bugs_and_defects", summary="s", findings=[f])
        report = _make_report(lenses=[section])
        parsed = json.loads(SarifRenderer().render(report))
        assert self._find_result_for(parsed, "F-MED")["level"] == "warning"

    def test_low_maps_to_note(self) -> None:
        f = _finding(id="F-LOW", severity=Severity.LOW, title="l")
        section = LensSection(lens="bugs_and_defects", summary="s", findings=[f])
        report = _make_report(lenses=[section])
        parsed = json.loads(SarifRenderer().render(report))
        assert self._find_result_for(parsed, "F-LOW")["level"] == "note"

    def test_info_maps_to_none(self) -> None:
        f = _finding(id="F-INFO", severity=Severity.INFO, title="i")
        section = LensSection(lens="bugs_and_defects", summary="s", findings=[f])
        report = _make_report(lenses=[section])
        parsed = json.loads(SarifRenderer().render(report))
        assert self._find_result_for(parsed, "F-INFO")["level"] == "none"


class TestRuleIdMapping:
    """`Finding.id` ↔ SARIF `result.ruleId` is exact."""

    def test_rule_id_equals_finding_id(self) -> None:
        f = _finding(id="F-abc123", severity=Severity.HIGH, title="t")
        section = LensSection(lens="bugs_and_defects", summary="s", findings=[f])
        report = _make_report(lenses=[section])
        parsed = json.loads(SarifRenderer().render(report))

        rule_ids = [r["ruleId"] for r in parsed["runs"][0]["results"]]
        assert "F-abc123" in rule_ids

    def test_unique_finding_ids_produce_unique_rules(self) -> None:
        findings = [
            _finding(id="F-1", severity=Severity.HIGH, title="t1"),
            _finding(id="F-2", severity=Severity.MEDIUM, title="t2"),
            _finding(id="F-3", severity=Severity.LOW, title="t3"),
        ]
        section = LensSection(lens="bugs_and_defects", summary="s", findings=findings)
        report = _make_report(lenses=[section])
        parsed = json.loads(SarifRenderer().render(report))

        rules = parsed["runs"][0]["tool"]["driver"]["rules"]
        rule_ids = [r["id"] for r in rules]
        assert sorted(rule_ids) == ["F-1", "F-2", "F-3"]
        # Each rule entry maps to one finding.
        assert len(rule_ids) == len(set(rule_ids))  # all unique

    def test_duplicate_finding_id_yields_single_rule(self) -> None:
        # Same `id` across two findings → one rule + two results.
        f1 = _finding(id="DUP", severity=Severity.HIGH, title="first")
        f2 = _finding(id="DUP", severity=Severity.MEDIUM, title="second")
        section = LensSection(lens="bugs_and_defects", summary="s", findings=[f1, f2])
        report = _make_report(lenses=[section])
        parsed = json.loads(SarifRenderer().render(report))

        rules = parsed["runs"][0]["tool"]["driver"]["rules"]
        results = parsed["runs"][0]["results"]
        dup_rules = [r for r in rules if r["id"] == "DUP"]
        dup_results = [r for r in results if r["ruleId"] == "DUP"]
        assert len(dup_rules) == 1
        assert len(dup_results) == 2


class TestLocationMapping:
    """`Finding.location` ↔ SARIF `locations[].physicalLocation` is exact."""

    def test_file_path_maps_to_artifact_location_uri(self) -> None:
        f = _finding(
            id="F-LOC", severity=Severity.HIGH, title="t",
            file_path="src/calculator.py", start_line=10, end_line=15,
        )
        section = LensSection(lens="bugs_and_defects", summary="s", findings=[f])
        report = _make_report(lenses=[section])
        parsed = json.loads(SarifRenderer().render(report))

        result = parsed["runs"][0]["results"][0]
        physical = result["locations"][0]["physicalLocation"]
        assert physical["artifactLocation"]["uri"] == "src/calculator.py"
        assert physical["region"]["startLine"] == 10
        assert physical["region"]["endLine"] == 15

    def test_no_location_yields_empty_locations(self) -> None:
        f = _finding(id="F-NOLOC", severity=Severity.INFO, title="t", file_path=None)
        section = LensSection(lens="bugs_and_defects", summary="s", findings=[f])
        report = _make_report(lenses=[section])
        parsed = json.loads(SarifRenderer().render(report))

        result = parsed["runs"][0]["results"][0]
        assert result["locations"] == []

    def test_only_start_line_emits_region_with_start_only(self) -> None:
        f = _finding(
            id="F-SL", severity=Severity.LOW, title="t",
            start_line=5, end_line=None,
        )
        section = LensSection(lens="bugs_and_defects", summary="s", findings=[f])
        report = _make_report(lenses=[section])
        parsed = json.loads(SarifRenderer().render(report))

        result = parsed["runs"][0]["results"][0]
        region = result["locations"][0]["physicalLocation"]["region"]
        assert region["startLine"] == 5
        assert "endLine" not in region


class TestProperties:
    """Per-finding + report-level `properties` carry domain metadata."""

    def test_result_properties_carry_lens_and_confidence(self) -> None:
        f = _finding(
            id="F-PROP", severity=Severity.MEDIUM, confidence=0.73,
            lens="improvements", title="t",
        )
        section = LensSection(lens="improvements", summary="s", findings=[f])
        report = _make_report(lenses=[section])
        parsed = json.loads(SarifRenderer().render(report))

        result = parsed["runs"][0]["results"][0]
        assert result["properties"]["confidence"] == 0.73
        assert result["properties"]["lens"] == "improvements"
        assert result["properties"]["severity"] == "medium"

    def test_run_properties_carry_libraries_and_warnings(self) -> None:
        libs = [
            LibraryRef(
                ecosystem="pypi", name="requests", current_version="2.0",
                is_outdated=True, manifest_path="requirements.txt",
            ),
        ]
        section = LensSection(
            lens="bugs_and_defects", summary="s", findings=[
                _finding(id="F-1", severity=Severity.HIGH, title="t"),
            ],
        )
        report = _make_report(
            lenses=[section],
            libraries=libs,
            warnings=["network slow"],
        )
        parsed = json.loads(SarifRenderer().render(report))

        run_props = parsed["runs"][0]["properties"]
        assert run_props["libraries"][0]["name"] == "requests"
        assert run_props["warnings"] == ["network slow"]

    def test_run_invocations_carry_execution_id_and_refs(self) -> None:
        section = LensSection(
            lens="bugs_and_defects", summary="s", findings=[
                _finding(id="F-1", severity=Severity.HIGH, title="t"),
            ],
        )
        report = _make_report(lenses=[section])
        parsed = json.loads(SarifRenderer().render(report))

        invocation = parsed["runs"][0]["invocations"][0]
        props = invocation["properties"]
        assert props["execution_id"] == "exec-123"
        assert props["base"] == "HEAD~1"
        assert props["head"] == "HEAD"


class TestEmptyReport:
    """An empty `ReviewReport` produces valid SARIF with `results == []`."""

    def test_empty_report_has_no_results(self) -> None:
        report = _make_report()  # no lenses, no libraries
        parsed = json.loads(SarifRenderer().render(report))
        assert parsed["runs"][0]["results"] == []
        assert parsed["runs"][0]["tool"]["driver"]["rules"] == []


class TestDeterministicOutput:
    """Same input produces identical bytes across calls."""

    def test_same_input_same_output(self) -> None:
        section = LensSection(
            lens="bugs_and_defects", summary="s", findings=[
                _finding(id="X", severity=Severity.HIGH, confidence=0.7, title="t"),
            ],
        )
        report = _make_report(lenses=[section])
        renderer = SarifRenderer()
        first = renderer.render(report)
        second = renderer.render(report)
        assert first == second
