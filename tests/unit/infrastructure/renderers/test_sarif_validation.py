"""SARIF schema-validation tests.

Validates every emitted SARIF document against the official SARIF 2.1.0
schema snapshot at `tests/golden/sarif-schema.json` (fetched from
<https://docs.oasis-open.org/sarif/sarif/v2.1.0/cos02/schemas/sarif-schema-2.1.0.json>).

If the schema snapshot is missing (network blocked at install time), the
tests skip with a clear reason rather than failing — the SARIF renderer
itself still emits the document, but we cannot mechanically verify the
schema match. When the snapshot is present, every render MUST validate
end-to-end against the OASIS schema.

The acceptance contract is in `openspec/specs/report-rendering/spec.md`
("SARIF validates against the 2.1.0 schema" scenario).
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from jsonschema import Draft7Validator
from jsonschema.exceptions import ValidationError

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
from git_diff_analyzer.infrastructure.renderers.sarif_renderer import SarifRenderer

SCHEMA_PATH = Path(__file__).resolve().parents[3] / "golden" / "sarif-schema.json"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _finding(
    *,
    id: str | None = None,
    lens: str,
    severity: Severity,
    confidence: float,
    title: str,
    file_path: str = "calculator.py",
    start_line: int = 1,
) -> Finding:
    """Build a `Finding` with a deterministic id for validation tests."""
    return Finding(
        id=id or uuid4().hex,
        lens=lens,
        severity=severity,
        title=title,
        description=f"description for {title}",
        rationale="rationale",
        location=FindingLocation(file_path=file_path, start_line=start_line),
        suggested_fix=f"patch hint for {title}",
        confidence=confidence,
        evidence=f"evidence for {title}",
    )


def _rich_report() -> ReviewReport:
    """Build a non-trivial `ReviewReport` with 3 findings + 2 libraries."""
    now = datetime(2026, 7, 6, 12, 0, 0, tzinfo=UTC)
    section_bugs = LensSection(
        lens="bugs_and_defects",
        summary="two findings across calculator.py",
        findings=[
            _finding(
                id="F-BUG-001", lens="bugs_and_defects",
                severity=Severity.HIGH, confidence=0.92,
                title="off-by-one", start_line=2,
            ),
            _finding(
                id="F-BUG-002", lens="bugs_and_defects",
                severity=Severity.MEDIUM, confidence=0.80,
                title="swallowed exception", start_line=4,
            ),
        ],
    )
    section_impr = LensSection(
        lens="improvements",
        summary="one improvement",
        findings=[
            _finding(
                id="F-IMP-001", lens="improvements",
                severity=Severity.LOW, confidence=0.65,
                title="extract safe indexing helper",
                file_path="calculator.py", start_line=2,
            ),
        ],
    )
    libraries = [
        LibraryRef(
            ecosystem="pypi", name="requests", current_version="2.0.0",
            latest_version="2.31.0", is_outdated=True, is_eol=False,
            advisory_ids=["GHSA-xxxx"], manifest_path="requirements.txt",
        ),
        LibraryRef(
            ecosystem="npm", name="lodash", current_version="4.17.20",
            latest_version="4.17.21", is_outdated=True, is_eol=False,
            manifest_path="frontend/package.json",
        ),
    ]
    return ReviewReport(
        tool=ToolMetadata(
            version="0.1.0", execution_id="exec-validation",
            started_at=now, finished_at=now,
        ),
        diff_metadata=DiffMetadata(
            repo="/tmp/repo", base="HEAD~1", head="HEAD",
            total_files=1, total_insertions=10, total_deletions=4,
        ),
        lenses=[section_bugs, section_impr],
        libraries=libraries,
        overall_severity=Severity.HIGH,
        total_findings=3,
        warnings=[],
    )


def _empty_report() -> ReviewReport:
    """An empty `ReviewReport` (no findings, no libraries)."""
    now = datetime(2026, 7, 6, 12, 0, 0, tzinfo=UTC)
    return ReviewReport(
        tool=ToolMetadata(
            version="0.1.0", execution_id="exec-empty",
            started_at=now, finished_at=now,
        ),
        diff_metadata=DiffMetadata(
            repo="/tmp/repo", base="HEAD~1", head="HEAD",
        ),
    )


# ---------------------------------------------------------------------------
# Schema loading helpers
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def sarif_schema() -> dict[str, object]:
    """Load the official SARIF 2.1.0 schema from the golden snapshot.

    Skip the entire module if the schema is not present (e.g. network
    blocked at `uv sync` time and the file was not committed yet).
    """
    if not SCHEMA_PATH.exists():
        pytest.skip(
            f"SARIF 2.1.0 schema snapshot missing at {SCHEMA_PATH}. "
            "Re-run the test environment with network access to download "
            "from "
            "https://docs.oasis-open.org/sarif/sarif/v2.1.0/cos02/schemas/sarif-schema-2.1.0.json"
        )
    with SCHEMA_PATH.open(encoding="utf-8") as fh:
        schema: dict[str, object] = json.load(fh)
    return schema


@pytest.fixture(scope="module")
def sarif_validator(sarif_schema: dict[str, object]) -> Draft7Validator:
    """Return a `Draft7Validator` pre-built against the official SARIF schema."""
    return Draft7Validator(sarif_schema)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestSarifSchemaExists:
    """The schema snapshot must be present for schema-level tests to run."""

    def test_schema_snapshot_exists(self) -> None:
        """The official OASIS SARIF 2.1.0 schema is committed at the expected path."""
        assert SCHEMA_PATH.exists(), (
            f"Expected {SCHEMA_PATH} to exist. Re-download from the OASIS "
            "SARIF 2.1.0 schema URL to refresh the golden snapshot."
        )

    def test_schema_snapshot_is_valid_json(self) -> None:
        """The snapshot must be parseable JSON Schema (Draft-07)."""
        if not SCHEMA_PATH.exists():
            pytest.skip("schema snapshot missing")
        with SCHEMA_PATH.open(encoding="utf-8") as fh:
            schema = json.load(fh)
        # Sanity: top-level metadata matches OASIS SARIF 2.1.0 JSON Schema.
        # The OASIS schema file itself does NOT carry a top-level
        # `version` field — that lives inside `properties.version.enum`
        # and is enforced against SARIF documents, not the schema.
        assert schema.get("$schema") == "http://json-schema.org/draft-07/schema#"
        assert schema.get("title", "").startswith(
            "Static Analysis Results Format (SARIF)"
        )
        assert "definitions" in schema
        # The SARIF `version` enum is what the SARIF *documents* must
        # satisfy; assert it here so we know we got the right schema.
        version_enum = (
            schema.get("properties", {}).get("version", {}).get("enum")
        )
        assert version_enum == ["2.1.0"], (
            f"Expected SARIF `version` enum ['2.1.0'], got {version_enum!r}"
        )


class TestSarifDocumentValidation:
    """Every emitted SARIF document MUST validate against the official schema."""

    def test_rich_report_validates_against_official_schema(
        self, sarif_validator: Draft7Validator,
    ) -> None:
        """A non-trivial report (3 findings, 2 lenses, 2 libraries) validates."""
        report = _rich_report()
        rendered = SarifRenderer().render(report)
        parsed = json.loads(rendered)

        errors = list(sarif_validator.iter_errors(parsed))
        assert errors == [], (
            "SARIF document does not validate against the OASIS 2.1.0 schema:\n"
            + "\n".join(f"  - {e.message} at {list(e.absolute_path)}" for e in errors)
        )

    def test_empty_report_validates_against_official_schema(
        self, sarif_validator: Draft7Validator,
    ) -> None:
        """An empty report still produces a structurally valid SARIF doc."""
        report = _empty_report()
        rendered = SarifRenderer().render(report)
        parsed = json.loads(rendered)

        errors = list(sarif_validator.iter_errors(parsed))
        assert errors == [], (
            "Empty SARIF document does not validate:\n"
            + "\n".join(f"  - {e.message}" for e in errors)
        )

    def test_rich_report_results_have_valid_levels(
        self, sarif_validator: Draft7Validator,
    ) -> None:
        """Every SARIF `result.level` is one of {error, warning, note, none}."""
        report = _rich_report()
        parsed = json.loads(SarifRenderer().render(report))

        for result in parsed["runs"][0]["results"]:
            assert result["level"] in {"error", "warning", "note", "none"}, (
                f"Invalid SARIF level {result['level']!r} for {result['ruleId']!r}"
            )

    def test_every_finding_has_corresponding_rule(
        self, sarif_validator: Draft7Validator,
    ) -> None:
        """Every result.ruleId must have a matching entry in tool.driver.rules.

        This is the spec scenario: ruleId matches Finding.id.
        """
        report = _rich_report()
        parsed = json.loads(SarifRenderer().render(report))

        run = parsed["runs"][0]
        rule_ids = {r["id"] for r in run["tool"]["driver"]["rules"]}
        result_rule_ids = {r["ruleId"] for r in run["results"]}
        # All ruleIds referenced by results must be declared as rules.
        assert result_rule_ids.issubset(rule_ids), (
            f"Results reference undeclared ruleIds: {result_rule_ids - rule_ids}"
        )

    def test_validation_failure_includes_actionable_path(
        self, sarif_validator: Draft7Validator,
    ) -> None:
        """When validation fails, `iter_errors` yields a usable path.

        Sanity test that the validator API surface we depend on is wired
        up. We assert two things:

          - the validator actually rejects the bad document;
          - the error chain includes a `version`-related entry (path or
            message), so consumers can locate the failing field.
        """
        # A deliberately invalid SARIF doc — wrong version.
        bad = {
            "version": "99.99.99",
            "runs": [{"tool": {"driver": {"name": "x"}}, "results": []}],
        }
        errors = list(sarif_validator.iter_errors(bad))
        assert errors, "expected at least one validation error"
        assert isinstance(errors[0], ValidationError)
        # The error path MUST include `version` (the field we broke)
        # OR the message MUST mention the bad value.
        version_referenced = any(
            list(err.absolute_path) == ["version"]
            or "version" in err.message
            or "'99.99.99'" in err.message
            for err in errors
        )
        assert version_referenced, (
            "expected at least one error to reference the `version` field "
            "or the bad value '99.99.99'"
        )
