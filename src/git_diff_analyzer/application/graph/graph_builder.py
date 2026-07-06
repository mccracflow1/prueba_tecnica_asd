"""LangGraph `StateGraph` builders for the multi-lens review pipeline.

Two builders are exposed:

- `build_single_lens_graph(...)` — PR-3's vertical slice. Linear graph:
  `prepare_diff -> lens_node -> synthesize`. Kept untouched for the
  existing integration test in `tests/integration/test_single_lens_pipeline.py`.
- `build_full_graph(...)` — PR-4's full fan-out + PR-5's library audit.
  Static parallel edges from `plan_lenses_node` to one lens node per
  `LensName` in `lens_specs` PLUS the non-LLM `library_audit` node.
  Every lens node funnels back into a single `synthesize` node.

Design choice: static parallel edges vs `langgraph.types.Send`.

We picked static parallel edges (Option A in the design) because:

1. The lens set is fixed at build time (the 6 code lenses + the
   library_audit node in PR-5). A router-based `Send` fan-out would be
   over-engineering for a closed set.
2. Static edges are declarative — `add_edge("plan_lenses_node", node_id)`
   reads as plain English and is easy to diff in code review.
3. LangGraph's Pregel model runs sibling nodes in the same superstep
   natively (see
   <https://docs.langchain.com/oss/python/langgraph/use-graph-api#run-graph-nodes-in-parallel>),
   so we get the parallelism without any explicit `Send` machinery.
4. `max_concurrency` still flows through `RunnableConfig`; the planner
   decides the cap and the graph builder passes it on. The graph itself
   doesn't need to know how many workers can run at once.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from langgraph.graph import END, StateGraph
from langgraph.graph.state import CompiledStateGraph

from git_diff_analyzer.application.graph.nodes import (
    make_lens_node,
    make_library_audit_node,
    make_plan_lenses_node,
    make_prepare_diff_node,
    make_synthesize_node,
)
from git_diff_analyzer.application.graph.state import AgentState
from git_diff_analyzer.domain.entities.lens import LensName, LensSpec
from git_diff_analyzer.domain.ports.git_port import GitPort
from git_diff_analyzer.domain.ports.llm_gateway import LLMGateway
from git_diff_analyzer.domain.ports.manifest_parser import ManifestParserRegistry
from git_diff_analyzer.domain.ports.report_renderer import RenderFormat, ReportRenderer
from git_diff_analyzer.domain.ports.version_advisory import VersionAdvisoryPort

__all__ = ["AgentState", "build_full_graph", "build_single_lens_graph"]


def build_single_lens_graph(
    *,
    lens: LensSpec,
    gateway: LLMGateway,
    git_port: GitPort,
) -> CompiledStateGraph[AgentState, Any, Any, Any]:
    """Build and compile the single-lens `StateGraph` (PR-3 slice).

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


def build_full_graph(
    *,
    gateway: LLMGateway,
    git_port: GitPort,
    lens_specs: dict[LensName, LensSpec],
    manifest_parsers: ManifestParserRegistry,
    advisory: VersionAdvisoryPort,
    renderers: dict[RenderFormat, ReportRenderer],
    output_dir: Path,
) -> CompiledStateGraph[AgentState, Any, Any, Any]:
    """Build and compile the multi-lens `StateGraph` (PR-4 + PR-5).

    Topology (static parallel fan-out via parallel edges):

        prepare_diff -> plan_lenses_node -> {lens_<name> for name in lens_specs}
                                              -> library_audit (non-LLM)
                                                  -> synthesize -> END

    The plan_lenses node runs once, inspects the loaded diff, and writes
    `state["plan"]` (a `LensPlan`). The lens nodes then run in parallel
    (Pregel superstep) and each appends a `LensSection` to the
    `lens_sections` reducer. The `library_audit` node runs in parallel
    with the lens nodes (sibling fan-out from `plan_lenses_node`); it
    inspects `state["file_changes"]` directly and emits findings based
    on the manifest parsers + advisory source. `synthesize` reads the
    plan and the accumulated sections to build the final `ReviewReport`.

    Args:
        gateway: LLM adapter (real Azure in prod, stub in tests).
        git_port: Git adapter used by `prepare_diff`.
        lens_specs: Mapping from lens identifier to its `LensSpec`. The
            graph registers one node per entry; nodes that are absent
            from this map are never invoked. Pass `LENS_SPECS` minus
            `LensName.LIBRARY_VERSION_AUDIT` when you want to skip the
            LLM-side slot for the audit lens — but the audit node is
            still wired.
        manifest_parsers: Parser registry used by the library_audit
            node to dispatch per manifest path.
        advisory: Advisory source used by the library_audit node
            (live `OsvDevAdvisory` or `OfflineSnapshotAdvisory`).
        renderers: Mapping of output format to its renderer. The
            `synthesize` node writes one artefact per renderer to
            `output_dir` after building the report. Per-renderer failures
            are isolated (recorded in `state["render_failures"]`) and never
            abort the pipeline.
        output_dir: Directory the rendered artefacts are written to
            (created if absent).

    Returns:
        A compiled LangGraph state machine ready to be invoked with the
        `repo`, `base`, `head` input keys. The returned `AgentState`
        carries the assembled `report` under the `report` key.
    """
    graph: StateGraph[AgentState, Any, Any, Any] = StateGraph(AgentState)

    # Linear preamble.
    graph.add_node("prepare_diff", make_prepare_diff_node(git_port))  # type: ignore[call-overload]
    graph.add_node("plan_lenses_node", make_plan_lenses_node())  # type: ignore[call-overload]
    graph.add_node(
        "synthesize",
        make_synthesize_node(renderers, output_dir),  # type: ignore[call-overload]
    )

    # Fan-out: one LLM lens node per spec, each connected from
    # `plan_lenses_node`. Each node has its own `lens_<name>` id so they
    # can be referenced individually if a future PR adds a router.
    #
    # The `LIBRARY_VERSION_AUDIT` spec is intentionally excluded here
    # because the audit lens is non-LLM and is wired separately by the
    # dedicated `library_audit` node below. Including it would create
    # a parallel "LLM lens" node that calls the gateway stub with no
    # useful effect and emits an empty `LensSection` to `lens_sections`,
    # duplicating the audit section the dedicated node already emits.
    for name, spec in lens_specs.items():
        if name is LensName.LIBRARY_VERSION_AUDIT:
            continue
        node_id = f"lens_{name.value}"
        graph.add_node(node_id, make_lens_node(spec, gateway))  # type: ignore[call-overload]
        # Static parallel edges: all lens nodes share the same predecessor
        # and the same successor. LangGraph runs them concurrently.
        graph.add_edge("plan_lenses_node", node_id)
        graph.add_edge(node_id, "synthesize")

    # PR-5: non-LLM `library_audit` node. Sibling of the LLM lens nodes,
    # independent of the plan (it runs whenever manifests are present in
    # the diff, regardless of which LLM lenses the plan selected).
    graph.add_node(
        "library_audit",
        make_library_audit_node(manifest_parsers, advisory),  # type: ignore[call-overload]
    )
    graph.add_edge("plan_lenses_node", "library_audit")
    graph.add_edge("library_audit", "synthesize")

    graph.set_entry_point("prepare_diff")
    graph.add_edge("prepare_diff", "plan_lenses_node")
    graph.add_edge("synthesize", END)

    return graph.compile()
