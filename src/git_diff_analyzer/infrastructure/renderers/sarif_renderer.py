"""SARIF 2.1.0 renderer for `ReviewReport`.

Maps our domain entities to the Static Analysis Results Format
(`https://docs.oasis-open.org/sarif/sarif/v2.1.0/os/sarif-v2.1.0-os.html`):

  - `Finding.id`      \u2192 SARIF `result.ruleId` and `tool.driver.rules[].id`
  - `Finding.severity` \u2192 SARIF `result.level` and
    `tool.driver.rules[].defaultConfiguration.level`:
      - CRITICAL, HIGH  \u2192 "error"
      - MEDIUM          \u2192 "warning"
      - LOW             \u2192 "note"
      - INFO            \u2192 "none"
  - `Finding.location.file_path`    \u2192
    `result.locations[].physicalLocation.artifactLocation.uri`
  - `Finding.location.start_line`   \u2192 `region.startLine`
  - `Finding.location.end_line`     \u2192 `region.endLine`
  - Per-finding domain metadata     \u2192 `result.properties.{confidence,
    rationale, evidence, suggested_fix, lens, severity}`
  - Report-level libraries + warnings \u2192 `runs[0].properties`

The mapping is documented in
`openspec/changes/multi-agent-git-diff-analyzer/exploration.md` (severity
table aligned with Qodana \u2194 SARIF) and validated in tests against
the official OASIS SARIF 2.1.0 JSON schema snapshot at
`tests/golden/sarif-schema.json`.

Public surface: `SarifRenderer` only. Implements the `ReportRenderer`
Protocol from `domain.ports.report_renderer`.
"""
from __future__ import annotations

import json
from datetime import UTC
from pathlib import Path

from git_diff_analyzer.domain.entities.review_report import (
    Finding,
    ReviewReport,
    Severity,
)
from git_diff_analyzer.domain.ports.report_renderer import (
    RenderError,
    RenderFormat,
)

# Mapping from our `Severity` enum to SARIF 2.1.0 `level` values.
# SARIF only allows `none | note | warning | error`, so we collapse our
# 5-level scale into the 4-level SARIF scale. The mapping matches the
# Qodana \u2194 SARIF convention (see exploration.md) and is reversible
# from `properties.severity` if needed.
_SARIF_LEVEL: dict[Severity, str] = {
    Severity.CRITICAL: "error",
    Severity.HIGH: "error",
    Severity.MEDIUM: "warning",
    Severity.LOW: "note",
    Severity.INFO: "none",
}


class SarifRenderer:
    """Render a `ReviewReport` as a SARIF 2.1.0 JSON document.

    Two `SarifRenderer` instances given the same input produce
    byte-identical output (the renderer is stateless; `json.dumps` with
    `sort_keys=True` + `indent=2` is the only ordering knob).

    Attributes:
        format: Always `RenderFormat.SARIF` (per the `ReportRenderer`
            protocol contract).
        TOOL_NAME: Hard-coded tool name baked into `tool.driver.name`.
        TOOL_VERSION: Tool version baked into `tool.driver.version`.
    """

    format: RenderFormat = RenderFormat.SARIF

    TOOL_NAME: str = "git-diff-analyzer"
    TOOL_VERSION: str = "0.1.0"
    SARIF_SCHEMA_URI: str = (
        "https://docs.oasis-open.org/sarif/sarif/v2.1.0/"
        "cos02/schemas/sarif-schema-2.1.0.json"
    )

    def write(self, report: ReviewReport, path: Path) -> None:
        """Render `report` to SARIF and write it to `path` (UTF-8).

        Args:
            report: The aggregated report.
            path: Destination path. Parent directory must already exist.

        Raises:
            RenderError: on serialization failure.
            OSError: on filesystem failure.
        """
        path.write_text(self.render(report), encoding="utf-8")

    def render(self, report: ReviewReport) -> str:
        """Return the SARIF 2.1.0 JSON document for `report`.

        Args:
            report: The aggregated report. Must be Pydantic-valid.

        Returns:
            A UTF-8 SARIF 2.1.0 document, pretty-printed (indent=2) and
            key-sorted (`sort_keys=True`) so two calls with the same
            input yield byte-identical output.

        Raises:
            RenderError: if JSON serialization fails for any reason. The
                original exception is chained via `raise ... from exc`.
        """
        try:
            sarif = self._build_sarif(report)
            return json.dumps(sarif, indent=2, sort_keys=True)
        except Exception as exc:
            raise RenderError(f"sarif render failed: {exc}") from exc

    def _build_sarif(self, report: ReviewReport) -> dict[str, object]:
        """Build the SARIF document as a plain `dict` (before `json.dumps`)."""
        end_time = (report.tool.finished_at or report.tool.started_at).astimezone(
            UTC
        )
        return {
            "$schema": self.SARIF_SCHEMA_URI,
            "version": "2.1.0",
            "runs": [
                {
                    "tool": {
                        "driver": {
                            "name": self.TOOL_NAME,
                            "version": self.TOOL_VERSION,
                            "informationUri": (
                                "https://github.com/example/git-diff-analyzer"
                            ),
                            "rules": self._rules(report),
                        },
                    },
                    "invocations": [
                        {
                            "executionSuccessful": True,
                            "endTimeUtc": end_time.isoformat(),
                            "properties": {
                                "execution_id": report.tool.execution_id,
                                "base": report.diff_metadata.base,
                                "head": report.diff_metadata.head,
                                "repo": report.diff_metadata.repo,
                            },
                        },
                    ],
                    "results": self._results(report),
                    "properties": {
                        "libraries": [
                            lib.model_dump(mode="json") for lib in report.libraries
                        ],
                        "warnings": list(report.warnings),
                    },
                },
            ],
        }

    def _rules(self, report: ReviewReport) -> list[dict[str, object]]:
        """Build the deduplicated `tool.driver.rules[]` array.

        Each unique `Finding.id` becomes exactly one rule entry. Findings
        that share an `id` collapse into a single rule (the SARIF spec
        expects `ruleId` to reference a declared rule).
        """
        seen: set[str] = set()
        rules: list[dict[str, object]] = []
        for section in report.lenses:
            for f in section.findings:
                if f.id in seen:
                    continue
                seen.add(f.id)
                rules.append(
                    {
                        "id": f.id,
                        "name": f.title[:64],
                        "shortDescription": {"text": f.title},
                        "fullDescription": {"text": f.description[:512]},
                        "defaultConfiguration": {
                            "level": _SARIF_LEVEL[f.severity],
                        },
                        "properties": {
                            "lens": f.lens,
                            "tags": ["git-diff-analyzer", f.lens],
                        },
                    },
                )
        return rules

    def _results(self, report: ReviewReport) -> list[dict[str, object]]:
        """Build the `runs[].results[]` array (one entry per finding)."""
        results: list[dict[str, object]] = []
        for section in report.lenses:
            for f in section.findings:
                results.append(self._result(f))
        return results

    def _result(self, f: Finding) -> dict[str, object]:
        """Build a single SARIF `result` entry from one `Finding`."""
        physical_location: dict[str, object] = {}
        if f.location and f.location.file_path:
            physical_location["artifactLocation"] = {"uri": f.location.file_path}
            region: dict[str, int] = {}
            if f.location.start_line is not None:
                region["startLine"] = f.location.start_line
            if f.location.end_line is not None:
                region["endLine"] = f.location.end_line
            if region:
                physical_location["region"] = region

        result: dict[str, object] = {
            "ruleId": f.id,
            "level": _SARIF_LEVEL[f.severity],
            "message": {"text": f.description},
            "locations": (
                [{"physicalLocation": physical_location}]
                if physical_location
                else []
            ),
            "properties": {
                "confidence": f.confidence,
                "rationale": f.rationale,
                "evidence": f.evidence,
                "suggested_fix": f.suggested_fix,
                "lens": f.lens,
                "severity": f.severity.value,
            },
        }
        return result


__all__ = ["SarifRenderer"]
