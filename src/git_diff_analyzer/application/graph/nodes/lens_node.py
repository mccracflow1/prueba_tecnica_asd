"""`lens_node` factory — wire a `LensSpec` to an `LLMGateway`.

PR-3 ships the simplest possible node: it iterates `state["chunks"]`,
calls `gateway.complete(...)` once per chunk with the lens system prompt
and the chunk text as the user prompt, accumulates findings, and emits a
single `LensSection`.

Per-chunk error handling:
- `LLMRateLimitError` is retried once with a 1 s sleep via `tenacity`.
- Any other `LLMGatewayError` (transport, parse, schema) emits a warning
  and skips the chunk. The lens never aborts the whole graph because of
  a single failed call — that's the spec's "graceful partial failure" rule.
- An empty chunk (no text, e.g. binary skip) is logged-and-skipped, never sent.
- Per-call `ModelUsage` is appended to `state["model_usage"]` via the
  `operator.add` reducer.

PR-4 will replace this single-lens implementation with a `Send`-based
parallel fan-out. The factory's signature stays the same so existing tests
keep working.
"""
from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel
from tenacity import (
    Retrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_fixed,
)

from git_diff_analyzer.application.graph.state import AgentState
from git_diff_analyzer.domain.entities.lens import LensOutput, LensSpec
from git_diff_analyzer.domain.entities.review_report import (
    Finding,
    LensSection,
    ModelUsage,
)
from git_diff_analyzer.domain.ports.llm_gateway import (
    LLMGateway,
    LLMGatewayError,
    LLMRateLimitError,
)

# Re-exported via the graph nodes __init__ for convenience.
__all__ = ["make_lens_node"]

# Per-chunk retry budget for rate-limit (429) errors. Per the multi-lens
# spec, the lens node MUST honour a `retry_policy`. PR-3 caps retries at 2
# (initial + 1 retry) so a persistent 429 surfaces within ~3 s rather than
# blocking the whole pipeline.
MAX_LENS_RETRIES: int = 2

# Fixed 1-second wait between retries — matches the PR-3 task description.
RATE_LIMIT_RETRY_WAIT_SECONDS: int = 1


def make_lens_node(
    spec: LensSpec,
    gateway: LLMGateway,
) -> Callable[[AgentState], dict[str, Any]]:
    """Build the `lens_node` for `spec`, backed by `gateway`.

    Args:
        spec: The lens specification (system prompt + output schema).
        gateway: The LLM adapter (real Azure client in prod, stub in tests).

    Returns:
        A LangGraph-compatible callable that takes `AgentState` and returns
        the partial update for the lens fan-out accumulator channels.
    """

    def lens_node(state: AgentState) -> dict[str, Any]:
        chunks = state.get("chunks") or []
        # When prepare_diff short-circuited an empty diff there is nothing
        # to do. Emit a single section with `skipped_reason` so downstream
        # consumers still see the lens in the report.
        if not chunks:
            return _section_with_skip_reason(
                spec,
                "no chunks to review (empty diff or binary-only diff)",
            )

        accumulated_findings: list[Finding] = []
        per_call_usages: list[ModelUsage] = []
        warnings: list[str] = []
        last_summary: str = ""

        for index, chunk in enumerate(chunks):
            if not chunk.text:
                # Empty chunk (binary or no hunks) — nothing to send.
                continue

            try:
                raw_response, usage = _complete_with_retry(
                    gateway,
                    system=spec.system_prompt,
                    user=chunk.text,
                    schema=spec.output_schema,
                    deployment=_deployment_from(gateway),
                )
            except LLMRateLimitError as exc:
                warnings.append(
                    f"lens_node[{spec.name.value}] chunk {index}: "
                    f"rate-limit retries exhausted: {exc}"
                )
                continue
            except LLMGatewayError as exc:
                warnings.append(
                    f"lens_node[{spec.name.value}] chunk {index}: "
                    f"gateway error: {exc}"
                )
                continue

            if not isinstance(raw_response, LensOutput):
                # Defensive — every adapter should already coerce to the
                # requested schema, but in case a future adapter returns
                # a different shape, skip rather than crash.
                warnings.append(
                    f"lens_node[{spec.name.value}] chunk {index}: "
                    f"unexpected response type {type(raw_response).__name__}"
                )
                continue

            response = raw_response

            last_summary = response.summary or last_summary
            accumulated_findings.extend(response.findings)
            per_call_usages.append(usage)

        section = LensSection(
            lens=spec.name.value,
            summary=last_summary or "No issues found.",
            findings=accumulated_findings,
        )

        update: dict[str, Any] = {
            "lens_findings": accumulated_findings,
            "lens_sections": [section],
            "model_usage": per_call_usages,
        }
        if warnings:
            update["warnings"] = warnings
        return update

    return lens_node


def _section_with_skip_reason(spec: LensSpec, reason: str) -> dict[str, Any]:
    """Build a `LensSection` update with a `skipped_reason` instead of findings.

    Args:
        spec: The lens spec (used for the `lens` identifier).
        reason: Human-readable reason for the skip.

    Returns:
        Partial state update with an empty section and a warning.
    """
    section = LensSection(
        lens=spec.name.value,
        summary="",
        findings=[],
        skipped_reason=reason,
    )
    return {
        "lens_findings": [],
        "lens_sections": [section],
        "model_usage": [],
        "warnings": [f"lens_node[{spec.name.value}]: {reason}"],
    }


def _complete_with_retry(
    gateway: LLMGateway,
    *,
    system: str,
    user: str,
    schema: type[BaseModel],
    deployment: str,
) -> tuple[BaseModel, ModelUsage]:
    """Call `gateway.complete(...)`, retrying once on `LLMRateLimitError`.

    Uses `tenacity` for the retry loop so the policy is declarative.

    Args:
        gateway: The LLM adapter.
        system: System prompt.
        user: User prompt.
        schema: Pydantic schema the response must conform to.
        deployment: Deployment name to record in `ModelUsage` when the
            adapter cannot provide its own.

    Returns:
        A `(BaseModel, ModelUsage)` tuple from the final successful call.
        The caller is expected to narrow the `BaseModel` to the concrete
        `LensOutput` subtype.

    Raises:
        LLMRateLimitError: when retries are exhausted.
        LLMGatewayError: on the first non-rate-limit error.
    """
    retrying = Retrying(
        retry=retry_if_exception_type(LLMRateLimitError),
        stop=stop_after_attempt(MAX_LENS_RETRIES),
        wait=wait_fixed(RATE_LIMIT_RETRY_WAIT_SECONDS),
        reraise=True,
    )

    started = time.perf_counter()
    response: BaseModel | None = None
    usage: ModelUsage | None = None
    for attempt in retrying:
        with attempt:
            response, usage = gateway.complete(
                system=system,
                user=user,
                schema=schema,
            )
            break  # success — exit the retry loop
    # tenacity guarantees `response` and `usage` are assigned at this point:
    # either the initial call succeeded, or a retry succeeded, or it re-raised.
    assert response is not None and usage is not None
    # `usage.latency_ms` is preferred when the adapter populates it.
    elapsed_ms = int((time.perf_counter() - started) * 1000)
    if usage.latency_ms <= 0:
        usage = usage.model_copy(update={"latency_ms": elapsed_ms})
    elif not usage.deployment:
        usage = usage.model_copy(update={"deployment": deployment})
    return response, usage


def _deployment_from(gateway: LLMGateway) -> str:
    """Best-effort deployment name for `ModelUsage`.

    The real Azure adapter exposes `deployment` as an attribute; the stub
    used in tests does not. Falling back to `"unknown"` keeps the field
    non-empty without inventing a value.
    """
    return getattr(gateway, "deployment", "unknown")
