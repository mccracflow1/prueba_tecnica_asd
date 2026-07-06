"""`library_version_audit` lens — non-LLM, pure adapter.

The lens does NOT call the LLM. Its `system_prompt` is required by the
`LensSpec` schema but unused at runtime — the graph builder never
instantiates a `langchain.agents.create_agent` for this lens; instead,
`make_library_audit_node(parsers, advisory)` wires the parsers +
advisory directly.

The `LensSpec` is still registered in `LENS_SPECS` so the planner can
include the lens in its plans and the synthesize step can emit a
`LensSection` for it.
"""
from __future__ import annotations

from git_diff_analyzer.domain.entities.lens import LensName, LensOutput, LensSpec

SYSTEM_PROMPT: str = """\
You are NOT invoked. This lens runs offline via manifest parsers + advisory
lookup. The system_prompt is required by the `LensSpec` schema but unused.

The library_version_audit node in the graph is the runtime entry point —
see `application.graph.nodes.library_audit`. It populates the
`LensSection.findings` list with one finding per outdated, vulnerable,
or end-of-life library detected in the changed manifests.
"""


SPEC: LensSpec = LensSpec(
    name=LensName.LIBRARY_VERSION_AUDIT,
    summary=(
        "Parses changed manifests (npm, PyPI, Cargo, Go, Maven, NuGet, Ruby) "
        "and queries osv.dev (or an offline snapshot) for outdated / "
        "vulnerable / end-of-life libraries. Non-LLM lens."
    ),
    system_prompt=SYSTEM_PROMPT,
    output_schema=LensOutput,
)


def get_spec() -> LensSpec:
    """Return the canonical `library_version_audit` spec.

    Wrapped in a function so future versions can swap in environment-
    specific overrides without breaking the import contract.
    """
    return SPEC


__all__ = ["SPEC", "SYSTEM_PROMPT", "get_spec"]
