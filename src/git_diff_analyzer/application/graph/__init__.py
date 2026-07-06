"""LangGraph StateGraph + AgentState TypedDict + graph builders.

PR-3 ships `build_single_lens_graph` (linear: prepare_diff → lens_node →
synthesize). PR-4 adds `build_full_graph` which fans the six code lenses
out in parallel via static edges, with `plan_lenses` deciding the lens
set, chunk cap, and concurrency cap.
"""
from git_diff_analyzer.application.graph.graph_builder import (
    build_full_graph,
    build_single_lens_graph,
)
from git_diff_analyzer.application.graph.state import AgentState

__all__ = [
    "AgentState",
    "build_full_graph",
    "build_single_lens_graph",
]
