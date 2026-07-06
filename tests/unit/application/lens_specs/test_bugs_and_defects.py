"""Unit tests for the `bugs_and_defects` lens spec.

These tests verify the lens spec is pure data, well-formed, and has the
contract the graph builder expects (system prompt non-empty, output schema
is `LensOutput`, name matches `LensName.BUGS_AND_DEFECTS`).
"""
from __future__ import annotations

from git_diff_analyzer.application.lens_specs import (
    BUGS_AND_DEFECTS_SPEC,
    LENS_SPECS,
)
from git_diff_analyzer.application.lens_specs.bugs_and_defects import (
    SPEC,
    SYSTEM_PROMPT,
    get_spec,
)
from git_diff_analyzer.domain.entities.lens import (
    LensName,
    LensOutput,
    LensSpec,
)


class TestSpecData:
    """`SPEC` exposes the right fields."""

    def test_name_is_bugs_and_defects(self) -> None:
        assert SPEC.name is LensName.BUGS_AND_DEFECTS

    def test_summary_non_empty(self) -> None:
        assert SPEC.summary
        assert isinstance(SPEC.summary, str)

    def test_system_prompt_non_empty(self) -> None:
        assert SPEC.system_prompt
        assert isinstance(SPEC.system_prompt, str)
        # The prompt mentions core bug categories (defensive against
        # accidental prompt trimming).
        assert "logic" in SPEC.system_prompt.lower() or "null" in SPEC.system_prompt.lower()

    def test_output_schema_is_lens_output(self) -> None:
        assert SPEC.output_schema is LensOutput


class TestSpecConstants:
    """`SYSTEM_PROMPT` is exported as a top-level string constant."""

    def test_system_prompt_matches_spec(self) -> None:
        assert SPEC.system_prompt == SYSTEM_PROMPT


class TestGetSpecFactory:
    """`get_spec()` returns the canonical spec."""

    def test_returns_same_instance_as_module_spec(self) -> None:
        spec = get_spec()
        assert spec.name is SPEC.name
        assert spec.summary == SPEC.summary
        assert spec.system_prompt == SPEC.system_prompt
        assert spec.output_schema is SPEC.output_schema

    def test_returns_lens_spec_instance(self) -> None:
        assert isinstance(get_spec(), LensSpec)


class TestRegistryExports:
    """`application.lens_specs` exposes the registry correctly."""

    def test_bugs_and_defects_spec_matches(self) -> None:
        assert BUGS_AND_DEFECTS_SPEC.name is LensName.BUGS_AND_DEFECTS

    def test_registry_contains_bugs_and_defects(self) -> None:
        assert LensName.BUGS_AND_DEFECTS in LENS_SPECS
        assert LENS_SPECS[LensName.BUGS_AND_DEFECTS] is BUGS_AND_DEFECTS_SPEC

    def test_registry_has_six_code_lens_entries_pr4(self) -> None:
        # PR-3 shipped exactly one lens; PR-4 adds the other five
        # code lenses. PR-5 adds `library_version_audit` so the registry
        # now holds 7 entries (6 code lenses + 1 audit lens).
        assert len(LENS_SPECS) == 7


class TestLensOutput:
    """`LensOutput` enforces its schema."""

    def test_minimal_construction(self) -> None:
        out = LensOutput(summary="ok", findings=[])
        assert out.summary == "ok"
        assert out.findings == []

    def test_findings_default_to_empty(self) -> None:
        out = LensOutput(summary="ok")
        assert out.findings == []
