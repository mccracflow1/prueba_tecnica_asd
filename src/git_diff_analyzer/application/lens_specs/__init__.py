"""Lens specifications registry.

PR-3 ships only the `bugs_and_defects` lens. PR-4 adds the remaining five
code lenses; PR-5 adds `library_version_audit` (the only non-LLM lens).

`LENS_SPECS` is a `dict[LensName, LensSpec]` keyed by the locked identifier,
so the planner (PR-4) and the orchestrator can look up a lens by name
without importing individual modules.
"""
from git_diff_analyzer.application.lens_specs.bugs_and_defects import get_spec
from git_diff_analyzer.domain.entities.lens import LensName, LensSpec

BUGS_AND_DEFECTS_SPEC: LensSpec = get_spec()

# Registry of every lens the orchestrator knows about. Order is the natural
# declaration order (insertion order on dicts is stable in CPython 3.7+).
LENS_SPECS: dict[LensName, LensSpec] = {
    LensName.BUGS_AND_DEFECTS: BUGS_AND_DEFECTS_SPEC,
}


__all__ = ["BUGS_AND_DEFECTS_SPEC", "LENS_SPECS"]
