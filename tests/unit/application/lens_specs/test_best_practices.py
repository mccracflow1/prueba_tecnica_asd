"""Unit tests for the `best_practices` lens spec."""
from __future__ import annotations

from git_diff_analyzer.application.lens_specs import best_practices
from git_diff_analyzer.domain.entities.lens import LensName
from tests.unit.application.lens_specs._spec_contract import assert_lens_spec


class TestSpecContract:
    """`best_practices` matches the shared spec contract."""

    def test_contract(self) -> None:
        assert_lens_spec(
            module=best_practices,
            expected_name=LensName.BEST_PRACTICES,
        )


class TestSpecGuidance:
    """`best_practices` mentions idiomatic-pattern keywords."""

    def test_mentions_naming(self) -> None:
        assert "naming" in best_practices.SYSTEM_PROMPT.lower()

    def test_mentions_testing(self) -> None:
        assert "testing" in best_practices.SYSTEM_PROMPT.lower()

    def test_mentions_logging(self) -> None:
        assert "logging" in best_practices.SYSTEM_PROMPT.lower()


class TestPromptIsAllowedToSkipSuggestedFix:
    """`best_practices` does NOT mandate `suggested_fix` (idiomatic rewrites are too large)."""

    def test_prompt_explains_optional_fix(self) -> None:
        assert "omit" in best_practices.SYSTEM_PROMPT.lower()
