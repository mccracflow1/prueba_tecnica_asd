"""Azure OpenAI gateway — `LLMGateway` implementation.

Built on top of `langchain_openai.AzureChatOpenAI` + the v1 structured-output
helpers (`langchain.agents.create_agent` or the lower-level
`with_structured_output(ProviderStrategy(...))`).

The spec (`openspec/specs/multi-lens-review/spec.md`) requires every lens to
be bound to `with_structured_output(ProviderStrategy(LensOutput))` with
`temperature=0`. PR-3 wires the adapter to use the lower-level path so the
adapter stays a single self-contained module independent of the agent
runtime — the graph builder calls `gateway.complete(...)` directly.

Hex boundary: this module is the ONLY place in the codebase that imports
`langchain_openai` or `openai`. The import-linter contract `no-llm-in-domain`
bans these imports from `domain/` and `application/ports.py`.
"""
from __future__ import annotations

import os
import time
from typing import Any

from langchain_openai import AzureChatOpenAI
from openai import RateLimitError as _OpenAIRateLimitError
from pydantic import BaseModel, SecretStr

from git_diff_analyzer.domain.entities.review_report import ModelUsage
from git_diff_analyzer.domain.ports.llm_gateway import (
    LLMGatewayError,
    LLMRateLimitError,
)

__all__ = ["AzureChatOpenAIGateway"]

# Default Azure OpenAI API version. Pinned per the spec to keep structured
# output behaviour stable across PRs.
DEFAULT_API_VERSION: str = "2025-04-01-preview"

# Env-var names read by `from_env()`. Centralised here so callers don't
# have to know which knobs to flip in their shell.
_ENV_API_KEY: str = "AZURE_OPENAI_API_KEY"
_ENV_ENDPOINT: str = "AZURE_OPENAI_ENDPOINT"
_ENV_DEPLOYMENT: str = "AZURE_OPENAI_DEPLOYMENT_NAME"
_ENV_API_VERSION: str = "OPENAI_API_VERSION"


class AzureChatOpenAIGateway:
    """Azure OpenAI chat-completion gateway with structured output.

    Each `complete` call:
      1. Builds (and caches) a `with_structured_output(schema, method="provider")`
         wrapper around the base `AzureChatOpenAI` client.
      2. Calls it with `[system_message, user_message]`.
      3. Times the round-trip, extracts token usage from
         `response.response_metadata["token_usage"]`, and returns both the
         parsed Pydantic instance and a `ModelUsage` row.

    Errors are translated to the domain types:
      - `openai.RateLimitError` → `LLMRateLimitError` (retry-eligible).
      - Any other `Exception` → `LLMGatewayError`, original chained.

    Args:
        deployment: The Azure deployment name (must be a chat-completion
            deployment configured for structured output).
        endpoint: The Azure resource endpoint, e.g.
            `https://my-resource.openai.azure.com/`.
        api_key: The API key for the resource.
        api_version: Azure OpenAI API version. Defaults to
            `2025-04-01-preview` per the spec.
        temperature: Sampling temperature. Defaults to `0.0` for
            deterministic review output.
    """

    def __init__(
        self,
        deployment: str,
        endpoint: str,
        api_key: str,
        api_version: str = DEFAULT_API_VERSION,
        temperature: float = 0.0,
    ) -> None:
        """Initialize the gateway with explicit credentials."""
        if not deployment:
            raise LLMGatewayError("AzureChatOpenAIGateway: deployment is required")
        if not endpoint:
            raise LLMGatewayError("AzureChatOpenAIGateway: endpoint is required")
        if not api_key:
            raise LLMGatewayError("AzureChatOpenAIGateway: api_key is required")

        self.deployment = deployment
        self.endpoint = endpoint
        self.api_version = api_version
        self.temperature = temperature

        self._client = AzureChatOpenAI(
            azure_deployment=deployment,
            azure_endpoint=endpoint,
            api_key=SecretStr(api_key),
            api_version=api_version,
            temperature=temperature,
        )
        # Per-schema structured-output clients (built lazily on first use).
        self._structured_cache: dict[type[BaseModel], Any] = {}

    @classmethod
    def from_env(cls) -> AzureChatOpenAIGateway:
        """Build a gateway from environment variables.

        Reads:
          - `AZURE_OPENAI_API_KEY`
          - `AZURE_OPENAI_ENDPOINT`
          - `AZURE_OPENAI_DEPLOYMENT_NAME`
          - `OPENAI_API_VERSION` (optional; defaults to the spec pin)

        Returns:
            A ready-to-use `AzureChatOpenAIGateway`.

        Raises:
            LLMGatewayError: with an actionable message naming the missing
                environment variables.
        """
        api_key = os.getenv(_ENV_API_KEY)
        endpoint = os.getenv(_ENV_ENDPOINT)
        deployment = os.getenv(_ENV_DEPLOYMENT)
        api_version = os.getenv(_ENV_API_VERSION, DEFAULT_API_VERSION)

        missing: list[str] = [
            name
            for name, value in (
                (_ENV_API_KEY, api_key),
                (_ENV_ENDPOINT, endpoint),
                (_ENV_DEPLOYMENT, deployment),
            )
            if not value
        ]
        if missing:
            raise LLMGatewayError(
                "AzureChatOpenAIGateway.from_env: missing required env vars: "
                + ", ".join(missing)
                + f" (api_version optional, defaults to {DEFAULT_API_VERSION!r})"
            )

        return cls(
            deployment=deployment or "",  # guarded by `missing` check above
            endpoint=endpoint or "",
            api_key=api_key or "",
            api_version=api_version,
        )

    def complete(
        self,
        *,
        system: str,
        user: str,
        schema: type[BaseModel],
    ) -> tuple[BaseModel, ModelUsage]:
        """Invoke the chat model and parse the response into `schema`.

        Args:
            system: System prompt.
            user: User prompt (the diff chunk).
            schema: Pydantic model the response should conform to.

        Returns:
            A `(parsed_schema_instance, usage_metadata)` pair.

        Raises:
            LLMRateLimitError: on 429.
            LLMGatewayError: on any other failure.
        """
        structured = self._structured_cache.get(schema)
        if structured is None:
            structured = self._client.with_structured_output(
                schema, method="json_schema",
            )
            self._structured_cache[schema] = structured

        from langchain_core.messages import HumanMessage, SystemMessage

        messages = [SystemMessage(content=system), HumanMessage(content=user)]

        started = time.perf_counter()
        try:
            response = structured.invoke(messages)
        except _OpenAIRateLimitError as exc:
            raise LLMRateLimitError(
                f"AzureChatOpenAI 429 (deployment={self.deployment!r}): {exc}"
            ) from exc
        except LLMGatewayError:
            # Already a domain error — re-raise without wrapping.
            raise
        except Exception as exc:
            raise LLMGatewayError(
                f"AzureChatOpenAI error (deployment={self.deployment!r}): {exc}"
            ) from exc
        elapsed_ms = int((time.perf_counter() - started) * 1000)

        # `response` is the parsed Pydantic instance when `with_structured_output`
        # succeeds. Defensive re-validation guards against future adapter changes.
        if not isinstance(response, schema):
            try:
                response = schema.model_validate(response)
            except Exception as exc:
                raise LLMGatewayError(
                    f"AzureChatOpenAI returned non-{schema.__name__}: "
                    f"{type(response).__name__}: {exc}"
                ) from exc

        usage = _extract_usage(response, deployment=self.deployment, elapsed_ms=elapsed_ms)
        return response, usage


def _extract_usage(
    response: BaseModel,
    *,
    deployment: str,
    elapsed_ms: int,
) -> ModelUsage:
    """Best-effort `ModelUsage` extraction from the response metadata.

    LangChain's `AzureChatOpenAI` exposes token counts via
    `response.response_metadata["token_usage"]` (or `usage_metadata` on the
    newer message-style responses). We probe both and fall back to zeros so
    downstream consumers never crash on a missing field.

    Args:
        response: The parsed Pydantic instance returned by the structured
            output adapter.
        deployment: The Azure deployment name.
        elapsed_ms: Wall-clock latency of the call, computed locally.

    Returns:
        A populated `ModelUsage`.
    """
    prompt_tokens = 0
    completion_tokens = 0

    metadata = getattr(response, "response_metadata", None)
    if isinstance(metadata, dict):
        token_usage = metadata.get("token_usage") or metadata.get("usage")
        if isinstance(token_usage, dict):
            prompt_tokens = int(token_usage.get("prompt_tokens") or 0)
            completion_tokens = int(token_usage.get("completion_tokens") or 0)
        elif token_usage is not None:
            prompt_tokens = int(
                getattr(token_usage, "prompt_tokens", 0) or 0
            )
            completion_tokens = int(
                getattr(token_usage, "completion_tokens", 0) or 0
            )

    # Fall back to `usage_metadata` (newer LangChain convention).
    if prompt_tokens == 0 and completion_tokens == 0:
        usage_metadata = getattr(response, "usage_metadata", None)
        if isinstance(usage_metadata, dict):
            prompt_tokens = int(usage_metadata.get("input_tokens") or 0)
            completion_tokens = int(usage_metadata.get("output_tokens") or 0)

    return ModelUsage(
        deployment=deployment,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        latency_ms=elapsed_ms,
    )
