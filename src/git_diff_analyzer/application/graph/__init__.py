"""LangGraph StateGraph + AgentState TypedDict + graph builder.

The graph is built by `build_single_lens_graph` and runs three nodes
linearly: `prepare_diff` → `lens_node` → `synthesize`. PR-4 will extend
the builder with `plan_lenses` + parallel fan-out.
"""
from git_diff_analyzer.application.graph.graph_builder import (
    build_single_lens_graph,
)
from git_diff_analyzer.application.graph.state import AgentState

__all__ = ["AgentState", "build_single_lens_graph"]
