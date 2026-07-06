"""Graph node factories — one callable per LangGraph node.

PR-3 ships three nodes, wired linearly by `build_single_lens_graph`:

    prepare_diff -> lens_node -> synthesize

PR-4 will add `plan_lenses` + `library_audit` and switch the lens wiring to
`Send`-based parallel fan-out.
"""
from git_diff_analyzer.application.graph.nodes.lens_node import (
    MAX_LENS_RETRIES,
    RATE_LIMIT_RETRY_WAIT_SECONDS,
    make_lens_node,
)
from git_diff_analyzer.application.graph.nodes.prepare_diff import (
    TOOL_VERSION,
    make_prepare_diff_node,
)
from git_diff_analyzer.application.graph.nodes.synthesize import (
    make_synthesize_node,
)

__all__ = [
    "MAX_LENS_RETRIES",
    "RATE_LIMIT_RETRY_WAIT_SECONDS",
    "TOOL_VERSION",
    "make_lens_node",
    "make_prepare_diff_node",
    "make_synthesize_node",
]
