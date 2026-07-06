"""Markdown renderer for `ReviewReport`.

Deterministic, severity-then-confidence sort, Jinja-free (we use plain
f-strings; the report is small enough to format in one pass with a
`StringIO` buffer).

The acceptance contract is in
`openspec/specs/report-rendering/spec.md` ("Markdown Sort and Structure"
requirement). The sort key inside each lens section is:

  1. `_SEV_ORDER[severity]` ascending — CRITICAL(0) ... INFO(4), so the
     most-severe finding is rendered first;
  2. `-confidence` descending — higher confidence wins on ties;
  3. `id` ascending — deterministic across runs when both severity and
     confidence tie.

The library table is sorted by `(ecosystem, name)` so two renderers given
the same report produce byte-identical Markdown.

Public surface: `MarkdownRenderer` only. Implements the `ReportRenderer`
Protocol from `domain.ports.report_renderer`.
"""
from __future__ import annotations

from io import StringIO
from pathlib import Path

from git_diff_analyzer.domain.entities.review_report import (
    Finding,
    LensSection,
    LibraryRef,
    ReviewReport,
    Severity,
)
from git_diff_analyzer.domain.ports.report_renderer import (
    RenderError,
    RenderFormat,
)

# Severity rank used to pick the executive-summary order and to order
# findings inside each lens section. Lower number = more severe (rendered
# first). Mirrors `_SEVERITY_RANK` in `domain/entities/review_report.py`
# but inverted because we want CRITICAL to sort FIRST.
_SEV_ORDER: dict[Severity, int] = {
    Severity.CRITICAL: 0,
    Severity.HIGH: 1,
    Severity.MEDIUM: 2,
    Severity.LOW: 3,
    Severity.INFO: 4,
}

# Emoji per severity. Picked for legibility on dark and light Markdown
# viewers (GitHub, VS Code, etc.).
_SEVERITY_EMOJI: dict[Severity, str] = {
    Severity.CRITICAL: "\U0001f534",  # 🔴
    Severity.HIGH: "\U0001f7e0",      # 🟠
    Severity.MEDIUM: "\U0001f7e1",    # 🟡
    Severity.LOW: "\U0001f535",       # 🔵
    Severity.INFO: "\u26aa",          # ⚪
}


class MarkdownRenderer:
    """Render a `ReviewReport` to a deterministic Markdown document.

    The renderer is intentionally stateless — two instances render the same
    input to byte-identical Markdown. It does NOT mutate `report` (the
    spec requires renderers to be non-destructive).

    Attributes:
        format: Always `RenderFormat.MARKDOWN` (per the `ReportRenderer`
            protocol contract).
    """

    format: RenderFormat = RenderFormat.MARKDOWN

    def write(self, report: ReviewReport, path: Path) -> None:
        """Render `report` to Markdown and write it to `path` (UTF-8).

        Args:
            report: The aggregated report.
            path: Destination path. Parent directory must already exist.

        Raises:
            RenderError: on serialization failure.
            OSError: on filesystem failure.
        """
        path.write_text(self.render(report), encoding="utf-8")

    def render(self, report: ReviewReport) -> str:
        """Return the Markdown representation of `report` as a single string.

        Args:
            report: The aggregated report. Must be Pydantic-valid.

        Returns:
            A UTF-8-friendly Markdown document containing (1) a header
            with execution metadata, (2) an executive summary line, (3)
            a per-library table (only when `report.libraries` is
            non-empty), (4) one `### <lens>` section per `LensSection`
            with findings sorted severity-then-confidence, (5) warnings
            (only when present), (6) a model-usage table (only when
            present), and (7) a footer with the tool version + render
            timestamp.

        Raises:
            RenderError: if rendering fails for any reason. The original
                exception is chained via `raise ... from exc`.
        """
        try:
            return self._render(report)
        except Exception as exc:
            raise RenderError(f"markdown render failed: {exc}") from exc

    def _render(self, report: ReviewReport) -> str:
        """Inner render — separated so the outer wrapper can translate exceptions."""
        buf = StringIO()

        # ---- header -----------------------------------------------------
        buf.write("# git-diff-analyzer review\n\n")
        buf.write(
            f"- **Execution ID**: `{report.tool.execution_id}`\n"
            f"- **Started**: {report.tool.started_at.isoformat()}\n"
            f"- **Repo**: `{report.diff_metadata.repo}`\n"
            f"- **Diff**: `{report.diff_metadata.base}` \u2192 "
            f"`{report.diff_metadata.head}`\n"
            f"- **Files**: {report.diff_metadata.total_files} "
            f"(+{report.diff_metadata.total_insertions}/"
            f"-{report.diff_metadata.total_deletions})\n"
            f"- **Overall severity**: "
            f"**{report.overall_severity.value.upper()}**\n"
            f"- **Total findings**: {report.total_findings}\n\n"
        )

        # ---- executive summary -----------------------------------------
        buf.write(self._executive_summary(report))
        buf.write("\n\n")

        # ---- libraries table (only when non-empty) ---------------------
        if report.libraries:
            buf.write("## Libraries under review\n\n")
            buf.write(
                "| Ecosystem | Name | Current | Latest | Outdated | EOL | Advisories |\n"
                "|---|---|---|---|---|---|---|\n"
            )
            for lib in sorted(
                report.libraries,
                key=lambda lib_: (lib_.ecosystem, lib_.name),
            ):
                latest = lib.latest_version or "\u2014"
                advisories = ", ".join(lib.advisory_ids) or "\u2014"
                buf.write(
                    f"| {lib.ecosystem} | `{lib.name}` | "
                    f"`{lib.current_version}` | `{latest}` | "
                    f"{'\u2705' if lib.is_outdated else '\u2014'} | "
                    f"{'\u2705' if lib.is_eol else '\u2014'} | "
                    f"{advisories} |\n"
                )
            buf.write("\n")

        # ---- lens sections ---------------------------------------------
        buf.write("## Lens findings\n\n")
        for section in report.lenses:
            buf.write(self._lens_section(section))
            buf.write("\n\n")

        # ---- warnings (only when non-empty) ---------------------------
        if report.warnings:
            buf.write("## Warnings\n\n")
            for w in report.warnings:
                buf.write(f"- \u26a0\ufe0f {w}\n")
            buf.write("\n")

        # ---- model usage (only when non-empty) ------------------------
        if report.model_usage:
            buf.write("## Model usage\n\n")
            buf.write("| Deployment | Prompt | Completion | Latency (ms) |\n")
            buf.write("|---|---|---|---|\n")
            for m in report.model_usage:
                buf.write(
                    f"| `{m.deployment}` | {m.prompt_tokens} | "
                    f"{m.completion_tokens} | {m.latency_ms} |\n"
                )
            buf.write("\n")

        # ---- footer ----------------------------------------------------
        # Use the report's own `finished_at` (falling back to `started_at`)
        # rather than wall-clock `datetime.now()` so two renders of the same
        # report are byte-identical, per this renderer's determinism contract.
        render_ts = (report.tool.finished_at or report.tool.started_at).isoformat()
        buf.write(
            f"\n_Generated by git-diff-analyzer v{report.tool.version} "
            f"at {render_ts}_\n"
        )
        return buf.getvalue()

    def _executive_summary(self, report: ReviewReport) -> str:
        """Build the executive summary block (counts per severity, top-down).

        Args:
            report: The aggregated report.

        Returns:
            A Markdown fragment starting with `## Executive summary` and
            ending with either "No findings." or "Findings by severity
            (top-down): N <sev>, N <sev>, ...". Severities with zero
            findings are omitted; the remaining severities appear in
            severity DESC order.
        """
        counts: dict[Severity, int] = {s: 0 for s in Severity}
        for section in report.lenses:
            for f in section.findings:
                counts[f.severity] += 1
        # Sort by `_SEV_ORDER` ascending, then drop zero entries.
        order = sorted(counts.items(), key=lambda kv: _SEV_ORDER[kv[0]])
        parts = [f"{n} {s.value}" for s, n in order if n > 0]
        if not parts:
            return "## Executive summary\n\nNo findings."
        return (
            "## Executive summary\n\n"
            "Findings by severity (top-down): " + ", ".join(parts) + "."
        )

    def _lens_section(self, section: LensSection) -> str:
        """Render one `LensSection` block.

        Args:
            section: The section to render. If `section.skipped_reason`
                is set, only the skip line is emitted (no findings).

        Returns:
            A Markdown fragment beginning with the lens heading line.
        """
        buf = StringIO()
        title = f"`{section.lens}`"
        if section.skipped_reason:
            return f"### {title}\n\n_Skipped: {section.skipped_reason}_\n"
        buf.write(f"### {title}\n\n")
        if section.summary:
            buf.write(f"{section.summary}\n\n")
        # Sort: severity ASC (in `_SEV_ORDER`), confidence DESC, id ASC.
        sorted_findings = sorted(
            section.findings,
            key=lambda f: (_SEV_ORDER[f.severity], -f.confidence, f.id),
        )
        if not sorted_findings:
            buf.write("_No findings._\n")
            return buf.getvalue()
        for f in sorted_findings:
            buf.write(self._finding_block(f))
            buf.write("\n")
        return buf.getvalue()

    def _finding_block(self, f: Finding) -> str:
        """Render one `Finding` block (header + meta + body).

        Args:
            f: The finding to render.

        Returns:
            A Markdown fragment starting with `#### <emoji> [<SEVERITY>]
            <title>`.
        """
        lines: list[str] = []
        emoji = _SEVERITY_EMOJI[f.severity]
        lines.append(f"#### {emoji} [{f.severity.value.upper()}] {f.title}")
        if f.location and f.location.file_path:
            loc = f"`{f.location.file_path}`"
            if f.location.start_line is not None:
                loc += f" line {f.location.start_line}"
                if (
                    f.location.end_line is not None
                    and f.location.end_line != f.location.start_line
                ):
                    loc += f"-{f.location.end_line}"
            lines.append(loc)
        lines.append(f"_Confidence: {f.confidence:.2f}_\n")
        lines.append(f"{f.description}")
        if f.rationale:
            lines.append(f"\n**Why this matters**: {f.rationale}")
        if f.evidence:
            lines.append(f"\n```\n{f.evidence}\n```")
        if f.suggested_fix:
            lines.append(f"\n**Suggested fix**:\n\n```diff\n{f.suggested_fix}\n```")
        return "\n".join(lines)


__all__ = ["LibraryRef", "MarkdownRenderer"]
