"""Live `osv.dev` advisory adapter.

Wraps `httpx.AsyncClient` with:

- 24 h TTL cache (in-memory, per-process, keyed by `(ecosystem, name, version)`).
- `tenacity` retry/back-off on 429 + 5xx + network errors (max 3 attempts,
  exponential with jitter).
- Graceful degradation: on irrecoverable failure, returns an empty
  `AdvisoryResult` and sets a class-level `last_warning` string that the
  library_audit node reads to append to `state["warnings"]`.

Endpoint: `POST https://api.osv.dev/v1/query` with body
`{"package": {"name": ..., "ecosystem": ...}, "version": ...}`.
Response: `{"vulns": [{"id": "GHSA-...", "aliases": ["CVE-..."]}]}`.

Per the spec (`openspec/specs/library-version-audit/spec.md`), this is
the live, default adapter. The offline snapshot adapter lives next door
(`offline_snapshot.py`) and is the fallback when this one signals
degraded mode.
"""
from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

from git_diff_analyzer.domain.entities.library import Ecosystem
from git_diff_analyzer.domain.ports.version_advisory import (
    AdvisoryResult,
    VersionAdvisoryError,
)

# Public osv.dev API surface. Stable since v1 (2022).
OSV_URL: str = "https://api.osv.dev/v1/query"

# Default cache TTL: 24 hours (matches `ADVISORY_TTL_HOURS=24` in the spec).
DEFAULT_TTL_SECONDS: int = 86_400

# Default request timeout (per HTTP attempt).
DEFAULT_TIMEOUT_SECONDS: float = 10.0

# Max retries on transient failures. Per spec: `OSV_MAX_RETRIES=3`.
MAX_ATTEMPTS: int = 3

# Alias prefixes we propagate from the osv.dev `aliases` array. Anything
# not matching one of these prefixes is dropped (avoids carrying
# internal/bug-tracker ids into the report).
_ALLOWED_ALIAS_PREFIXES: tuple[str, ...] = ("CVE-", "GHSA-", "PYSEC-", "RUSTSEC-")


class OsvDevAdvisory:
    """Live `osv.dev` advisory adapter.

    The class also exposes a class-level `last_warning: str | None` so the
    library_audit node can surface the most recent degradation message
    via the report's `warnings[]` channel without having to wire a
    per-call channel.

    Args:
        ttl_seconds: Cache TTL in seconds (default 24 h).
        timeout_seconds: Per-attempt HTTP timeout (default 10 s).
        http_client: Optional pre-configured `httpx.AsyncClient`. When
            omitted the adapter owns its own client (caller MUST
            `await aclose()` when done). Tests inject a `respx`-mocked
            client so the network is never touched.
    """

    # Class-level so the library_audit node can read the most recent
    # degradation message without threading a channel through every
    # `lookup` call. Reset to `None` on every successful lookup.
    last_warning: str | None = None

    def __init__(
        self,
        *,
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        """Initialize the adapter.

        Args:
            ttl_seconds: Cache TTL in seconds.
            timeout_seconds: Per-attempt HTTP timeout in seconds.
            http_client: Optional `httpx.AsyncClient` (test seam).
        """
        self._ttl = ttl_seconds
        self._timeout = timeout_seconds
        self._client = http_client or httpx.AsyncClient(timeout=timeout_seconds)
        self._owns_client = http_client is None
        self._cache: dict[tuple[str, str, str], tuple[float, AdvisoryResult]] = {}

    async def lookup(
        self,
        *,
        ecosystem: Ecosystem,
        name: str,
        version: str,
    ) -> AdvisoryResult:
        """Return advisories for `(ecosystem, name, version)` via osv.dev.

        Args:
            ecosystem: Ecosystem identifier.
            name: Package name.
            version: Package version.

        Returns:
            An `AdvisoryResult`. On irrecoverable failure (network + cache
            miss) the result is empty and `OsvDevAdvisory.last_warning`
            is set to a human-readable string.
        """
        key = (ecosystem.value, name, version)
        now = time.monotonic()
        cached = self._cache.get(key)
        if cached is not None:
            ts, result = cached
            if now - ts < self._ttl:
                return result

        payload: dict[str, Any] | None = None
        try:
            async for attempt in AsyncRetrying(
                stop=stop_after_attempt(MAX_ATTEMPTS),
                wait=wait_exponential_jitter(initial=0.5, max=4.0),
                retry=retry_if_exception_type(
                    (httpx.HTTPError, asyncio.TimeoutError)
                ),
                reraise=True,
            ):
                with attempt:
                    payload = await self._query(ecosystem, name, version)
        except (TimeoutError, httpx.HTTPError, VersionAdvisoryError) as exc:
            OsvDevAdvisory.last_warning = (
                f"osv.dev unreachable: {type(exc).__name__}: {exc}"
            )
            return AdvisoryResult(
                ecosystem=ecosystem,
                name=name,
                version=version,
            )

        # `payload` is non-None when the retry loop returned without
        # re-raising (every attempt succeeded). Defensive fallback to
        # an empty dict keeps the parse step safe even if tenacity's
        # type story drifts in a future release.
        result = _to_result(ecosystem, name, version, payload or {})
        self._cache[key] = (now, result)
        OsvDevAdvisory.last_warning = None
        return result

    async def _query(
        self,
        ecosystem: Ecosystem,
        name: str,
        version: str,
    ) -> dict[str, Any]:
        """Issue the osv.dev POST and return the parsed JSON body.

        Args:
            ecosystem: Ecosystem identifier.
            name: Package name.
            version: Package version.

        Returns:
            Parsed JSON body. Empty dict when osv.dev responds 200 with
            no vulns (we don't raise on empty results — that's a normal
            "clean" answer).

        Raises:
            httpx.HTTPError: on transport / non-2xx status.
            VersionAdvisoryError: when the response body isn't JSON.
        """
        body = {
            "package": {
                "name": name,
                "ecosystem": _osv_ecosystem(ecosystem),
            },
            "version": version,
        }
        response = await self._client.post(OSV_URL, json=body)
        response.raise_for_status()
        try:
            result: dict[str, Any] = response.json()
        except ValueError as exc:
            raise VersionAdvisoryError(
                f"osv.dev: response is not JSON for {ecosystem.value}/{name}/{version}"
            ) from exc
        return result

    async def aclose(self) -> None:
        """Close the owned httpx client (no-op for injected clients)."""
        if self._owns_client:
            await self._client.aclose()


def _to_result(
    ecosystem: Ecosystem,
    name: str,
    version: str,
    payload: dict[str, Any],
) -> AdvisoryResult:
    """Convert an osv.dev payload to an `AdvisoryResult`.

    Args:
        ecosystem: The ecosystem queried.
        name: The package name.
        version: The package version.
        payload: Parsed osv.dev response body.

    Returns:
        An `AdvisoryResult` with deduplicated advisory ids.
    """
    vulns = payload.get("vulns") or []
    advisory_ids: list[str] = []
    for vuln in vulns:
        if not isinstance(vuln, dict):
            continue
        primary = vuln.get("id")
        if isinstance(primary, str) and primary:
            advisory_ids.append(primary)
        for alias in vuln.get("aliases") or []:
            if not isinstance(alias, str):
                continue
            if any(alias.startswith(prefix) for prefix in _ALLOWED_ALIAS_PREFIXES):
                advisory_ids.append(alias)
    # Dedupe while preserving insertion order.
    seen: set[str] = set()
    deduped: list[str] = []
    for adv_id in advisory_ids:
        if adv_id in seen:
            continue
        seen.add(adv_id)
        deduped.append(adv_id)
    return AdvisoryResult(
        ecosystem=ecosystem,
        name=name,
        version=version,
        advisory_ids=deduped,
    )


def _osv_ecosystem(ecosystem: Ecosystem) -> str:
    """Map our `Ecosystem` enum to the osv.dev ecosystem string.

    Args:
        ecosystem: Our enum value.

    Returns:
        The osv.dev canonical ecosystem identifier (e.g. `"crates.io"`
        for our `CARGO` enum).
    """
    return {
        Ecosystem.NPM: "npm",
        Ecosystem.PYPI: "PyPI",
        Ecosystem.CARGO: "crates.io",
        Ecosystem.GO: "Go",
        Ecosystem.MAVEN: "Maven",
        Ecosystem.NUGET: "NuGet",
        Ecosystem.RUBYGEMS: "RubyGems",
    }[ecosystem]


__all__ = [
    "DEFAULT_TIMEOUT_SECONDS",
    "DEFAULT_TTL_SECONDS",
    "MAX_ATTEMPTS",
    "OSV_URL",
    "OsvDevAdvisory",
]
