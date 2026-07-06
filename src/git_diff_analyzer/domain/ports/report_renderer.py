"""ReportRenderer — Protocol for output formats.

Hex boundary: implementations live in `infrastructure/renderers/`. Domain
code imports only this Protocol and the `RenderFormat` enum.

The `write` method has a default body in the Protocol's docstring only — in
practice each adapter implements both `render` (string) and `write` (file)
so a renderer can fail before touching disk.
"""
from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Protocol, runtime_checkable

from git_diff_analyzer.domain.entities.review_report import ReviewReport


class RenderFormat(StrEnum):
    """Closed set of output formats the CLI knows about.

    PR-3 ships only `JSON`. `MARKDOWN` and `SARIF` land in PR-6.
    """

    MARKDOWN = "markdown"
    SARIF = "sarif"
    JSON = "json"


class RenderError(RuntimeError):
    """Raised when a renderer cannot serialize a `ReviewReport`.

    The original exception MUST be chained via `raise … from exc` by the
    adapter so the orchestrator can log a meaningful traceback without
    parsing the user-facing message.
    """


# Canonical on-disk filename per format, per the `report-rendering` spec's
# "Renderer Selection" requirement (Markdown → report.md, SARIF →
# results.sarif, JSON → report.json). The synthesize node and the CLI both
# consume this map so the naming has a single source of truth.
CANONICAL_FILENAME: dict[RenderFormat, str] = {
    RenderFormat.MARKDOWN: "report.md",
    RenderFormat.SARIF: "results.sarif",
    RenderFormat.JSON: "report.json",
}


@runtime_checkable
class ReportRenderer(Protocol):
    """Render a `ReviewReport` to a string and optionally write it to disk.

    `render` is the pure function (no I/O). `write` calls `render` and then
    writes the result to `path` using UTF-8 encoding. Adapters MAY override
    `write` if they need a different on-disk encoding or atomic-rename
    semantics, but the default body in the protocol docstring is the
    contract most adapters should follow.
    """

    format: RenderFormat

    def render(self, report: ReviewReport) -> str:
        """Return the rendered report as a string.

        Args:
            report: The aggregated report. Must already be Pydantic-valid.

        Returns:
            The serialized representation. Encoding is format-specific
            (JSON = UTF-8 text, Markdown = UTF-8 text, SARIF = UTF-8 JSON).

        Raises:
            RenderError: on any serialization failure.
        """
        ...

    def write(self, report: ReviewReport, path: Path) -> None:
        """Render `report` and write the result to `path` (UTF-8).

        Args:
            report: The aggregated report.
            path: Destination path. Parent directory must already exist.

        Raises:
            RenderError: on serialization failure.
            OSError: on filesystem failure.
        """
        path.write_text(self.render(report), encoding="utf-8")


__all__ = ["CANONICAL_FILENAME", "RenderError", "RenderFormat", "ReportRenderer"]
