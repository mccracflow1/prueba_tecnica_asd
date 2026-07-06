"""Unit tests for the `feature_identification` lens spec."""
from __future__ import annotations

from git_diff_analyzer.application.lens_specs import feature_identification
from git_diff_analyzer.domain.entities.lens import LensName
from tests.unit.application.lens_specs._spec_contract import assert_lens_spec


class TestSpecContract:
    """`feature_identification` matches the shared spec contract."""

    def test_contract(self) -> None:
        assert_lens_spec(
            module=feature_identification,
            expected_name=LensName.FEATURE_IDENTIFICATION,
        )


class TestSeverityFloor:
    """`feature_identification` forbids CRITICAL severity."""

    def test_prompt_disallows_critical(self) -> None:
        prompt_lower = feature_identification.SYSTEM_PROMPT.lower()
        # The prompt must explicitly tell the model never to use CRITICAL.
        assert "do not" in prompt_lower and "critical" in prompt_lower


class TestSpecGuidance:
    """`feature_identification` describes what each finding must capture."""

    def test_mentions_backwards_compatibility(self) -> None:
        prompt_lower = feature_identification.SYSTEM_PROMPT.lower()
        assert (
            "backwards-compatibility" in prompt_lower
            or "backwards compatibility" in prompt_lower
        )

    def test_mentions_surface_area(self) -> None:
        assert "surface area" in feature_identification.SYSTEM_PROMPT.lower()

    def test_mentions_test_coverage(self) -> None:
        assert "test coverage" in feature_identification.SYSTEM_PROMPT.lower()
