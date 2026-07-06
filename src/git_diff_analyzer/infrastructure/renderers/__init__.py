"""Report renderers: Markdown + SARIF 2.1.0 + JSON.

PR-3 ships `JsonRenderer` — the lossless contract from
`openspec/specs/report-rendering/spec.md`. PR-6 adds `MarkdownRenderer`
and `SarifRenderer` to round out the renderer triad.

The CLI (`interfaces/cli.py`, PR-7) selects one via `--format {md,sarif,
json,all}` and writes the canonical filenames `report.md`, `results.sarif`,
`report.json` per the spec's "Renderer Selection" requirement.
"""
from git_diff_analyzer.infrastructure.renderers.json_renderer import (
    JsonRenderer,
    render_to_dict,
)
from git_diff_analyzer.infrastructure.renderers.markdown_renderer import (
    MarkdownRenderer,
)
from git_diff_analyzer.infrastructure.renderers.sarif_renderer import (
    SarifRenderer,
)

__all__ = [
    "JsonRenderer",
    "MarkdownRenderer",
    "SarifRenderer",
    "render_to_dict",
]
