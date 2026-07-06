"""Graph node factories — one callable per LangGraph node.

PR-3 ships three nodes wired linearly by `build_single_lens_graph`:

    prepare_diff -> lens_node -> synthesize

PR-4 adds `plan_lenses` and switches the lens wiring to parallel fan-out
via `build_full_graph` (one `lens_<name>` node per registered spec).
"""
from git_diff_analyzer.application.graph.nodes.lens_node import (
    MAX_LENS_RETRIES,
    RATE_LIMIT_RETRY_WAIT_SECONDS,
    make_lens_node,
)
from git_diff_analyzer.application.graph.nodes.plan_lenses import (
    make_plan_lenses_node,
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
    "make_plan_lenses_node",
    "make_prepare_diff_node",
    "make_synthesize_node",
]
