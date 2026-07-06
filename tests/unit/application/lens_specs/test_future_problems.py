"""Unit tests for the `future_problems` lens spec."""
from __future__ import annotations

from git_diff_analyzer.application.lens_specs import future_problems
from git_diff_analyzer.domain.entities.lens import LensName
from tests.unit.application.lens_specs._spec_contract import assert_lens_spec


class TestSpecContract:
    """`future_problems` matches the shared spec contract."""

    def test_contract(self) -> None:
        assert_lens_spec(
            module=future_problems,
            expected_name=LensName.FUTURE_PROBLEMS,
        )


class TestSpecGuidance:
    """`future_problems` covers every category the task list specifies."""

    def test_mentions_scalability(self) -> None:
        assert "scalability" in future_problems.SYSTEM_PROMPT.lower()

    def test_mentions_breaking_api(self) -> None:
        assert "breaking" in future_problems.SYSTEM_PROMPT.lower()

    def test_mentions_deprecated(self) -> None:
        assert "deprecated" in future_problems.SYSTEM_PROMPT.lower()

    def test_mentions_performance(self) -> None:
        assert "performance" in future_problems.SYSTEM_PROMPT.lower()

    def test_mentions_security(self) -> None:
        assert "security" in future_problems.SYSTEM_PROMPT.lower()

    def test_mentions_compliance(self) -> None:
        assert "compliance" in future_problems.SYSTEM_PROMPT.lower()
