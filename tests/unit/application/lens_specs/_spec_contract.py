"""Shared test scaffolding for the 5 sibling lens specs added in PR-4.

Each lens spec shares the same shape: pure data, system prompt 200-400
words, name matches a `LensName` enum entry, output schema is `LensOutput`,
and the spec is registered in `LENS_SPECS`.

`assert_lens_spec` checks all the above invariants so individual test
classes can focus on the lens-specific behaviour (severity guidance,
suggested_fix rules, etc.).
"""
from __future__ import annotations

from typing import Protocol

from git_diff_analyzer.application.lens_specs import LENS_SPECS
from git_diff_analyzer.domain.entities.lens import LensName, LensOutput, LensSpec

# Spec-wide word-count window per PR-4 task 4.2.
MIN_PROMPT_WORDS: int = 200
MAX_PROMPT_WORDS: int = 400


class _HasSpec(Protocol):
    SPEC: LensSpec
    SYSTEM_PROMPT: str

    def get_spec(self) -> LensSpec: ...


def assert_lens_spec(
    *,
    module: _HasSpec,
    expected_name: LensName,
) -> None:
    """Run the full battery of invariants every lens spec must satisfy.

    Args:
        module: The lens-spec module exposing `SPEC`, `SYSTEM_PROMPT`,
            and `get_spec()`.
        expected_name: The `LensName` the spec MUST identify itself as.
    """
    spec = module.SPEC
    assert spec.name is expected_name
    assert isinstance(spec.summary, str) and spec.summary
    assert isinstance(spec.system_prompt, str) and spec.system_prompt

    word_count = len(spec.system_prompt.split())
    assert MIN_PROMPT_WORDS <= word_count <= MAX_PROMPT_WORDS, (
        f"system prompt must be {MIN_PROMPT_PROMPT_RANGE_STRING()} words, got {word_count}"
    )

    # Spec promises the output schema is the shared `LensOutput` envelope.
    assert spec.output_schema is LensOutput

    # `get_spec()` returns the same canonical instance.
    assert module.get_spec() is spec

    # Registry contains the spec under the expected name.
    assert LENS_SPECS[expected_name] is spec

    # Every lens prompt must start with a "You are …" persona anchor and
    # call out the severity scale + field schema the model is asked to
    # populate. This is the only piece of text the lens prompt MUST
    # contain to satisfy the multi-lens-review spec.
    prompt_lower = spec.system_prompt.lower()
    assert "you are" in prompt_lower[:80], (
        f"prompt for {expected_name.value} must open with a 'You are …' persona"
    )
    for token in ("severity", "confidence", "evidence"):
        assert token in prompt_lower, (
            f"prompt for {expected_name.value} must mention {token!r}"
        )


def MIN_PROMPT_WORDS_STR() -> str:
    """Helper kept for readability of failure messages."""
    return str(MIN_PROMPT_WORDS)


def MAX_PROMPT_WORDS_STR() -> str:
    """Helper kept for readability of failure messages."""
    return str(MAX_PROMPT_WORDS)


def MIN_PROMPT_PROMPT_RANGE_STRING() -> str:
    """Helper kept for readability of failure messages."""
    return f"{MIN_PROMPT_WORDS}-{MAX_PROMPT_WORDS}"
