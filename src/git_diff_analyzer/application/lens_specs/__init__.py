"""Lens specifications registry.

PR-3 shipped `bugs_and_defects`. PR-4 adds the remaining five code lenses.
PR-5 will add `library_version_audit` (the only non-LLM lens).

`LENS_SPECS` is a `dict[LensName, LensSpec]` keyed by the locked identifier,
so the planner and the orchestrator can look up a lens by name without
importing individual modules.
"""
from git_diff_analyzer.application.lens_specs.best_practices import (
    get_spec as _get_best_practices,
)
from git_diff_analyzer.application.lens_specs.bugs_and_defects import (
    get_spec as _get_bugs_and_defects,
)
from git_diff_analyzer.application.lens_specs.feature_identification import (
    get_spec as _get_feature_identification,
)
from git_diff_analyzer.application.lens_specs.future_problems import (
    get_spec as _get_future_problems,
)
from git_diff_analyzer.application.lens_specs.improvements import (
    get_spec as _get_improvements,
)
from git_diff_analyzer.application.lens_specs.maintainability_risk import (
    get_spec as _get_maintainability_risk,
)
from git_diff_analyzer.domain.entities.lens import LensName, LensSpec

BEST_PRACTICES_SPEC: LensSpec = _get_best_practices()
BUGS_AND_DEFECTS_SPEC: LensSpec = _get_bugs_and_defects()
FEATURE_IDENTIFICATION_SPEC: LensSpec = _get_feature_identification()
FUTURE_PROBLEMS_SPEC: LensSpec = _get_future_problems()
IMPROVEMENTS_SPEC: LensSpec = _get_improvements()
MAINTAINABILITY_RISK_SPEC: LensSpec = _get_maintainability_risk()

# Registry of every lens the orchestrator knows about. Order is the natural
# declaration order (insertion order on dicts is stable in CPython 3.7+).
LENS_SPECS: dict[LensName, LensSpec] = {
    LensName.BEST_PRACTICES: BEST_PRACTICES_SPEC,
    LensName.IMPROVEMENTS: IMPROVEMENTS_SPEC,
    LensName.FEATURE_IDENTIFICATION: FEATURE_IDENTIFICATION_SPEC,
    LensName.BUGS_AND_DEFECTS: BUGS_AND_DEFECTS_SPEC,
    LensName.MAINTAINABILITY_RISK: MAINTAINABILITY_RISK_SPEC,
    LensName.FUTURE_PROBLEMS: FUTURE_PROBLEMS_SPEC,
}


__all__ = [
    "BEST_PRACTICES_SPEC",
    "BUGS_AND_DEFECTS_SPEC",
    "FEATURE_IDENTIFICATION_SPEC",
    "FUTURE_PROBLEMS_SPEC",
    "IMPROVEMENTS_SPEC",
    "LENS_SPECS",
    "MAINTAINABILITY_RISK_SPEC",
]
