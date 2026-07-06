"""LangGraph `StateGraph` builder for the single-lens vertical slice.

PR-3 ships the minimal graph:

    prepare_diff -> lens_node -> synthesize

PR-4 will add `plan_lenses` + `Send`-based parallel fan-out + a separate
`library_audit` node (PR-5), and rename this helper to `build_full_graph`
or similar. For now the contract is intentionally tiny: callers pass in
the lens spec, the LLM gateway, and the git port, and they get back a
compiled `StateGraph` ready to `invoke`.
"""
from __future__ import annotations

from typing import Any

from langgraph.graph import END, StateGraph
from langgraph.graph.state import CompiledStateGraph

from git_diff_analyzer.application.graph.nodes import (
    make_lens_node,
    make_prepare_diff_node,
    make_synthesize_node,
)
from git_diff_analyzer.application.graph.state import AgentState
from git_diff_analyzer.domain.entities.lens import LensSpec
from git_diff_analyzer.domain.ports.git_port import GitPort
from git_diff_analyzer.domain.ports.llm_gateway import LLMGateway

__all__ = ["AgentState", "build_single_lens_graph"]


def build_single_lens_graph(
    *,
    lens: LensSpec,
    gateway: LLMGateway,
    git_port: GitPort,
) -> CompiledStateGraph[AgentState, Any, Any, Any]:
    """Build and compile the single-lens `StateGraph`.

    The graph is linear and deterministic:

        prepare_diff -> lens_node -> synthesize -> END

    Args:
        lens: Lens specification the lens node should run.
        gateway: LLM adapter (real Azure in prod, stub in tests).
        git_port: Git adapter used by `prepare_diff`.

    Returns:
        A compiled LangGraph state machine. Callers invoke it with the
        input keys (`repo`, `base`, `head`) and receive the populated
        `AgentState` (including the assembled `report`) back.
    """
    graph: StateGraph[AgentState, Any, Any, Any] = StateGraph(AgentState)

    graph.add_node("prepare_diff", make_prepare_diff_node(git_port))  # type: ignore[call-overload]
    graph.add_node("lens_node", make_lens_node(lens, gateway))  # type: ignore[call-overload]
    graph.add_node("synthesize", make_synthesize_node())  # type: ignore[call-overload]

    graph.set_entry_point("prepare_diff")
    graph.add_edge("prepare_diff", "lens_node")
    graph.add_edge("lens_node", "synthesize")
    graph.add_edge("synthesize", END)

    return graph.compile()
