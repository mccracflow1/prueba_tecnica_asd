"""Unit tests for the `improvements` lens spec."""
from __future__ import annotations

from git_diff_analyzer.application.lens_specs import improvements
from git_diff_analyzer.domain.entities.lens import LensName
from tests.unit.application.lens_specs._spec_contract import assert_lens_spec


class TestSpecContract:
    """`improvements` matches the shared spec contract."""

    def test_contract(self) -> None:
        assert_lens_spec(
            module=improvements,
            expected_name=LensName.IMPROVEMENTS,
        )


class TestSpecGuidance:
    """`improvements` covers the refactor categories the task list specifies."""

    def test_mentions_extract_method(self) -> None:
        assert "extract method" in improvements.SYSTEM_PROMPT.lower()

    def test_mentions_dry(self) -> None:
        assert "dry" in improvements.SYSTEM_PROMPT.lower()

    def test_mentions_magic_numbers(self) -> None:
        assert "magic" in improvements.SYSTEM_PROMPT.lower()

    def test_mentions_modern_syntax(self) -> None:
        assert "modernise" in improvements.SYSTEM_PROMPT.lower()


class TestSuggestedFixIsRequired:
    """`improvements` MUST always emit `suggested_fix`."""

    def test_prompt_requires_suggested_fix(self) -> None:
        prompt_lower = improvements.SYSTEM_PROMPT.lower()
        assert "suggested_fix" in improvements.SYSTEM_PROMPT
        assert "required" in prompt_lower or "must" in prompt_lower
