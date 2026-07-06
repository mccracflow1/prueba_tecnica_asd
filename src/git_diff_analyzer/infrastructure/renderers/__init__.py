"""Report renderers: Markdown + SARIF 2.1.0 + JSON.

PR-3 ships only `JsonRenderer` — the lossless contract from
`openspec/specs/report-rendering/spec.md`. `MarkdownRenderer` and
`SarifRenderer` land in PR-6.
"""
from git_diff_analyzer.infrastructure.renderers.json_renderer import (
    JsonRenderer,
    render_to_dict,
)

__all__ = ["JsonRenderer", "render_to_dict"]
