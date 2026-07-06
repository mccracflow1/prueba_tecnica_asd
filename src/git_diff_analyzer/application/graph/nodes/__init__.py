"""Graph node factories — one callable per LangGraph node.

PR-3 ships three nodes wired linearly by `build_single_lens_graph`:

    prepare_diff -> lens_node -> synthesize

PR-4 adds `plan_lenses` and switches the lens wiring to parallel fan-out
via `build_full_graph` (one `lens_<name>` node per registered spec).

PR-5 adds the non-LLM `library_audit` node. It runs in parallel with
the six LLM lens nodes (sibling fan-out from `plan_lenses_node`) but
operates on the full `file_changes` list rather than per-chunk data.
"""
from git_diff_analyzer.application.graph.nodes.lens_node import (
    MAX_LENS_RETRIES,
    RATE_LIMIT_RETRY_WAIT_SECONDS,
    make_lens_node,
)
from git_diff_analyzer.application.graph.nodes.library_audit import (
    LIBRARY_AUDIT_LENS,
    make_library_audit_node,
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
    "LIBRARY_AUDIT_LENS",
    "MAX_LENS_RETRIES",
    "RATE_LIMIT_RETRY_WAIT_SECONDS",
    "TOOL_VERSION",
    "make_lens_node",
    "make_library_audit_node",
    "make_plan_lenses_node",
    "make_prepare_diff_node",
    "make_synthesize_node",
]
