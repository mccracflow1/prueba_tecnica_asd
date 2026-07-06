"""Unit tests for the `maintainability_risk` lens spec."""
from __future__ import annotations

from git_diff_analyzer.application.lens_specs import maintainability_risk
from git_diff_analyzer.domain.entities.lens import LensName
from tests.unit.application.lens_specs._spec_contract import assert_lens_spec


class TestSpecContract:
    """`maintainability_risk` matches the shared spec contract."""

    def test_contract(self) -> None:
        assert_lens_spec(
            module=maintainability_risk,
            expected_name=LensName.MAINTAINABILITY_RISK,
        )


class TestSpecGuidance:
    """`maintainability_risk` covers every category the task list specifies."""

    def test_mentions_cyclomatic_complexity(self) -> None:
        assert (
            "cyclomatic" in maintainability_risk.SYSTEM_PROMPT.lower()
        )

    def test_mentions_deep_nesting(self) -> None:
        assert "nest" in maintainability_risk.SYSTEM_PROMPT.lower()

    def test_mentions_long_methods(self) -> None:
        assert "long" in maintainability_risk.SYSTEM_PROMPT.lower()

    def test_mentions_god_modules(self) -> None:
        assert "god" in maintainability_risk.SYSTEM_PROMPT.lower()

    def test_mentions_dead_code(self) -> None:
        assert "dead code" in maintainability_risk.SYSTEM_PROMPT.lower()

    def test_mentions_magic_strings(self) -> None:
        assert "magic" in maintainability_risk.SYSTEM_PROMPT.lower()

    def test_mentions_todo_fixme(self) -> None:
        prompt = maintainability_risk.SYSTEM_PROMPT.lower()
        assert "todo" in prompt
        assert "fixme" in prompt
