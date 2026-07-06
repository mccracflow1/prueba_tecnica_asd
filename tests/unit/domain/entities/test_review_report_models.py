"""Tests for `ReviewReport`, `Finding`, `Severity`, and the related
aggregate value objects added in PR-3.

Focus: Pydantic validation, defaults, and `max_severity` semantics.
"""
from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from git_diff_analyzer.domain.entities.review_report import (
    Finding,
    FindingLocation,
    LensSection,
    LibraryRef,
    ModelUsage,
    ReviewReport,
    Severity,
    ToolMetadata,
    max_severity,
)


class TestSeverity:
    """`Severity` is a string-valued enum usable as a Pydantic field."""

    def test_enum_values(self) -> None:
        assert Severity.CRITICAL.value == "critical"
        assert Severity.HIGH.value == "high"
        assert Severity.MEDIUM.value == "medium"
        assert Severity.LOW.value == "low"
        assert Severity.INFO.value == "info"


class TestMaxSeverity:
    """`max_severity` picks the highest rank; INFO for empty input."""

    def test_empty_returns_info(self) -> None:
        assert max_severity([]) is Severity.INFO

    def test_single_value(self) -> None:
        assert max_severity([Severity.LOW]) is Severity.LOW

    def test_max_of_mixed(self) -> None:
        assert max_severity([Severity.LOW, Severity.CRITICAL]) is Severity.CRITICAL
        assert max_severity([Severity.MEDIUM, Severity.HIGH, Severity.LOW]) is Severity.HIGH

    def test_info_is_lower_than_low(self) -> None:
        # Defensive: the rank table order shouldn't drift.
        assert max_severity([Severity.INFO, Severity.LOW]) is Severity.LOW


class TestFinding:
    """`Finding` validates inputs and applies defaults."""

    def test_minimal_finding(self) -> None:
        finding = Finding(
            id="abc",
            lens="bugs_and_defects",
            severity=Severity.HIGH,
            title="off-by-one",
            description="loop runs one past end",
            rationale="index error",
            confidence=0.85,
        )
        assert finding.location is None
        assert finding.suggested_fix is None
        assert finding.evidence is None

    def test_confidence_must_be_in_unit_interval(self) -> None:
        with pytest.raises(ValidationError):
            Finding(
                id="abc",
                lens="bugs_and_defects",
                severity=Severity.HIGH,
                title="x",
                description="d",
                rationale="r",
                confidence=1.5,
            )

        with pytest.raises(ValidationError):
            Finding(
                id="abc",
                lens="bugs_and_defects",
                severity=Severity.HIGH,
                title="x",
                description="d",
                rationale="r",
                confidence=-0.1,
            )

    def test_title_max_length_enforced(self) -> None:
        with pytest.raises(ValidationError):
            Finding(
                id="abc",
                lens="bugs_and_defects",
                severity=Severity.HIGH,
                title="x" * 121,
                description="d",
                rationale="r",
                confidence=0.5,
            )

    def test_invalid_severity_rejected(self) -> None:
        with pytest.raises(ValidationError):
            Finding(
                id="abc",
                lens="bugs_and_defects",
                severity="panic",  # type: ignore[arg-type]
                title="x",
                description="d",
                rationale="r",
                confidence=0.5,
            )


class TestLensSection:
    """`LensSection` has sensible defaults."""

    def test_minimal_section(self) -> None:
        section = LensSection(lens="bugs_and_defects", summary="ok")
        assert section.findings == []
        assert section.skipped_reason is None


class TestLibraryRef:
    """`LibraryRef` validates inputs."""

    def test_minimal_library_ref(self) -> None:
        ref = LibraryRef(
            ecosystem="npm",
            name="lodash",
            current_version="4.0.0",
            is_outdated=True,
            manifest_path="package.json",
        )
        assert ref.latest_version is None
        assert ref.is_eol is False
        assert ref.advisory_ids == []


class TestModelUsage:
    """`ModelUsage` defaults to zero usage."""

    def test_default_usage(self) -> None:
        usage = ModelUsage(deployment="x")
        assert usage.prompt_tokens == 0
        assert usage.completion_tokens == 0
        assert usage.latency_ms == 0


class TestToolMetadata:
    """`ToolMetadata` is locked to `name='git-diff-analyzer'`."""

    def test_default_name(self) -> None:
        now = datetime(2026, 7, 6, tzinfo=UTC)
        tool = ToolMetadata(version="0.1.0", execution_id="x", started_at=now)
        assert tool.name == "git-diff-analyzer"

    def test_finished_at_optional(self) -> None:
        now = datetime(2026, 7, 6, tzinfo=UTC)
        tool = ToolMetadata(version="0.1.0", execution_id="x", started_at=now)
        assert tool.finished_at is None


class TestReviewReport:
    """`ReviewReport` defaults and validation."""

    def test_minimal_report(self) -> None:
        now = datetime(2026, 7, 6, tzinfo=UTC)
        tool = ToolMetadata(version="0.1.0", execution_id="x", started_at=now)
        from git_diff_analyzer.domain.entities.diff import DiffMetadata

        report = ReviewReport(
            tool=tool,
            diff_metadata=DiffMetadata(repo="/x", base="a", head="b"),
        )
        assert report.schema_version == "1.0.0"
        assert report.overall_severity is Severity.INFO
        assert report.total_findings == 0
        assert report.lenses == []
        assert report.libraries == []
        assert report.execution_seconds == 0.0
        assert report.warnings == []
        assert report.model_usage == []

    def test_schema_version_is_locked(self) -> None:
        now = datetime(2026, 7, 6, tzinfo=UTC)
        tool = ToolMetadata(version="0.1.0", execution_id="x", started_at=now)
        from git_diff_analyzer.domain.entities.diff import DiffMetadata

        with pytest.raises(ValidationError):
            ReviewReport(
                tool=tool,
                diff_metadata=DiffMetadata(repo="/x", base="a", head="b"),
                schema_version="2.0.0",  # type: ignore[arg-type]
            )


class TestFindingLocation:
    """`FindingLocation` allows partial information."""

    def test_minimal_location(self) -> None:
        loc = FindingLocation(file_path="x.py")
        assert loc.hunk_header is None
        assert loc.start_line is None
        assert loc.end_line is None
