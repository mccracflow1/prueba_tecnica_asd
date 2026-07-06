"""LLMGateway — Protocol for any chat-completion provider.

Hex boundary: implementations live in `infrastructure/llm/`. Domain code
imports only this Protocol. The contract is intentionally minimal — one
`complete` call that takes a system prompt, a user prompt, and a Pydantic
schema to enforce on the response.

Why a Protocol (and not an ABC): keeps adapters duck-typed, makes stubbing
trivial in tests (just write a class with the right method), and the
import-linter hex contract stays easy to enforce (the protocol has zero
non-stdlib deps).
"""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from pydantic import BaseModel

from git_diff_analyzer.domain.entities.review_report import ModelUsage


class LLMGatewayError(RuntimeError):
    """Generic LLM transport / parse failure.

    Wraps any non-rate-limit error from the upstream provider. The original
    exception MUST be chained via `raise … from exc` by the adapter.
    """


class LLMRateLimitError(LLMGatewayError):
    """429 from upstream; retry-eligible per the lens `retry_policy` (PR-4).

    Inherits from `LLMGatewayError` so callers that don't care about the
    retry-eligibility distinction can catch the base class and still handle
    rate limits correctly.
    """


@runtime_checkable
class LLMGateway(Protocol):
    """Chat-completion gateway. Implementations MUST enforce structured output.

    The `schema` argument is the Pydantic model the response should conform
    to. Azure's `with_structured_output(ProviderStrategy(schema))` (PR-3
    adapter) achieves this at the wire level; tests use a stub that just
    validates the dict before returning.
    """

    def complete(
        self,
        *,
        system: str,
        user: str,
        schema: type[BaseModel],
    ) -> tuple[BaseModel, ModelUsage]:
        """Invoke the chat model and parse the response into `schema`.

        Args:
            system: System prompt (lens instructions).
            user: User prompt (the diff chunk).
            schema: Pydantic model the response should conform to.

        Returns:
            A `(parsed_schema_instance, usage_metadata)` pair. The parsed
            instance MUST validate against `schema`; adapters that hand the
            raw response to Pydantic should re-validate defensively.

        Raises:
            LLMGatewayError: on transport / parse / structured-output
                failure.
            LLMRateLimitError: on 429 (callers may retry per
                `retry_policy`).
        """
        ...


__all__ = [
    "LLMGateway",
    "LLMGatewayError",
    "LLMRateLimitError",
]
