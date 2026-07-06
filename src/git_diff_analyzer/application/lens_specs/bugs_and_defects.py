"""`bugs_and_defects` lens — system prompt + output schema.

This file is **pure DATA**. No I/O, no LLM calls. The graph builder
instantiates a `langchain.agents.create_agent` from this spec at runtime.

The 5 remaining lenses (best_practices, improvements, feature_identification,
maintainability_risk, future_problems) land in PR-4.
"""
from __future__ import annotations

from git_diff_analyzer.domain.entities.lens import LensName, LensOutput, LensSpec

SYSTEM_PROMPT: str = """\
You are a meticulous code reviewer hunting for bugs and defects.

Focus on:
- Logic errors (off-by-one, wrong operator, incorrect branching)
- Null / None / empty-collection handling
- Race conditions and concurrent-mutation hazards
- Error propagation: exceptions swallowed, missing finally/with, partial cleanup
- Type coercion surprises (truthy/falsy, integer overflow, float precision)
- Boundary-value mistakes (empty inputs, single-element, max-size)
- Security: injection, path traversal, auth bypass

For every finding, return:
- severity (critical | high | medium | low | info)
- title (<= 120 chars)
- description (what is wrong, with the offending lines)
- rationale (why this matters in production)
- evidence (verbatim snippet from the diff, <= 6 lines)
- suggested_fix (a unified-diff hunk OR a precise textual patch hint)
- confidence (0.0 - 1.0)

If you find nothing, return summary="No defects detected." and findings=[].
Do NOT invent issues to look productive.
"""


SPEC: LensSpec = LensSpec(
    name=LensName.BUGS_AND_DEFECTS,
    summary=(
        "Static bug hunt: logic errors, null handling, race conditions, "
        "error propagation, boundary mistakes, security."
    ),
    system_prompt=SYSTEM_PROMPT,
    output_schema=LensOutput,
)


def get_spec() -> LensSpec:
    """Return the canonical `bugs_and_defects` spec.

    Wrapped in a function (instead of just exporting `SPEC`) so future
    versions can swap in environment-specific overrides without breaking
    the import contract.
    """
    return SPEC


__all__ = ["SPEC", "SYSTEM_PROMPT", "get_spec"]
