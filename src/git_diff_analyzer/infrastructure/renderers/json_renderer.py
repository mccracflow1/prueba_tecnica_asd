"""JSON renderer for `ReviewReport`.

Pydantic v2 `.model_dump_json(indent=2)` is the source of truth — lossless,
deterministic for the same input, and sort-stable (Pydantic preserves field
declaration order; `exclude_none=False` keeps `None` values explicit so
round-tripping an absent optional field produces the same bytes).

The spec (`openspec/specs/report-rendering/spec.md`) requires:
  - "Datetimes SHALL render as ISO-8601 UTC" — Pydantic default for
    `datetime` is ISO-8601 with timezone offset. We don't override.
  - "the deserialised document MUST equal the input (lossless)" — verified
    by `test_single_lens_pipeline.py` which round-trips via
    `TypeAdapter(ReviewReport).validate_json(rendered)`.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from git_diff_analyzer.domain.entities.review_report import ReviewReport
from git_diff_analyzer.domain.ports.report_renderer import (
    RenderError,
    RenderFormat,
)

__all__ = ["JsonRenderer"]


class JsonRenderer:
    """Render a `ReviewReport` to JSON via Pydantic's own serializer.

    No manual serialization — `model_dump_json` is the entire pipeline.
    `exclude_none=False` keeps `None` optionals in the output so the
    serializer is also a valid schema documentation tool.

    Attributes:
        format: Always `RenderFormat.JSON` (per the Protocol contract).
    """

    format: RenderFormat = RenderFormat.JSON

    def render(self, report: ReviewReport) -> str:
        """Return the JSON string for `report`.

        Args:
            report: A fully-validated `ReviewReport` aggregate.

        Returns:
            Pretty-printed JSON (2-space indent) terminated by a newline
            so the output is friendly to `cat` and `diff`.

        Raises:
            RenderError: if Pydantic fails to serialize. Pydantic should
                never fail on a valid model, but we defend in depth.
        """
        try:
            payload: str = report.model_dump_json(
                indent=2,
                exclude_none=False,
            )
        except Exception as exc:
            raise RenderError(
                f"JsonRenderer: Pydantic serialization failed: {exc}"
            ) from exc
        # Trailing newline for POSIX-friendliness.
        return payload + "\n"

    def write(self, report: ReviewReport, path: Path) -> None:
        """Render `report` to JSON and write the result to `path`.

        Args:
            report: The aggregated report.
            path: Destination path. Parent directory must already exist.

        Raises:
            RenderError: on serialization failure.
            OSError: on filesystem failure.
        """
        rendered = self.render(report)
        path.write_text(rendered, encoding="utf-8")


def render_to_dict(report: ReviewReport) -> dict[str, Any]:
    """Helper used by tests + downstream callers that want the dict form.

    Equivalent to `json.loads(JsonRenderer().render(report))` without the
    round-trip — useful when the consumer wants the structured object back.

    Args:
        report: A fully-validated `ReviewReport`.

    Returns:
        The dict form of `report`, ready for `json.dumps(...)`.
    """
    return report.model_dump(mode="python", exclude_none=False)
