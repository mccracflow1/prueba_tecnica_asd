"""VersionAdvisory — Protocol for vulnerability / EOL data sources.

Hex boundary: implementations live in `infrastructure/advisories/`.
Domain code imports only this Protocol and `AdvisoryResult`.

The `lookup` method intentionally returns `AdvisoryResult | Awaitable[AdvisoryResult]`
because the live `osv.dev` adapter is async (httpx async client + tenacity
async retry) while the offline snapshot adapter is synchronous (plain file
read). The library_audit node checks `inspect.isawaitable(result)` and awaits
it when needed — the protocol surface stays a single method so callers don't
have to branch by adapter type.

See `openspec/specs/library-version-audit/spec.md` for the scenario catalogue
each adapter must satisfy.
"""
from __future__ import annotations

from collections.abc import Awaitable
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, Field

from git_diff_analyzer.domain.entities.library import Ecosystem


class AdvisoryResult(BaseModel):
    """Result of one advisory lookup for a `(ecosystem, name, version)` tuple.

    Attributes:
        ecosystem: The ecosystem the lookup was for.
        name: Package name.
        version: Package version.
        advisory_ids: CVE / GHSA / OSV ids matching the package+version.
            Empty list when the package is clean.
        is_eol: True when the upstream data source reports the package as
            end-of-life (no longer maintained).
        is_outdated: True when a newer version exists upstream.
        latest_version: The latest stable version known to the data source,
            when available. `None` for offline snapshots that don't ship
            version metadata.
    """

    ecosystem: Ecosystem
    name: str
    version: str
    advisory_ids: list[str] = Field(default_factory=list, description="CVE / GHSA / OSV ids.")
    is_eol: bool = False
    is_outdated: bool = False
    latest_version: str | None = None


class VersionAdvisoryError(RuntimeError):
    """Raised when an advisory lookup fails irrecoverably.

    Network + cache miss + no fallback → raise. Implementations MUST
    degrade gracefully (return an empty `AdvisoryResult` + record a
    warning via the registry's `last_warning`) when at least one of the
    recovery strategies (cache / offline snapshot) succeeds.
    """


@runtime_checkable
class VersionAdvisoryPort(Protocol):
    """Protocol every advisory source must implement.

    The single `lookup` method may return either an `AdvisoryResult` (sync)
    or an `Awaitable[AdvisoryResult]` (async). Callers should use
    `inspect.isawaitable(result)` to discriminate.
    """

    def lookup(
        self,
        *,
        ecosystem: Ecosystem,
        name: str,
        version: str,
    ) -> AdvisoryResult | Awaitable[AdvisoryResult]:
        """Return advisories for `(ecosystem, name, version)`.

        Args:
            ecosystem: The ecosystem identifier (one of `Ecosystem`).
            name: Package name.
            version: Package version string.

        Returns:
            An `AdvisoryResult` (sync adapters) or an `Awaitable[AdvisoryResult]`
            (async adapters). Callers should detect the awaitable via
            `inspect.isawaitable(...)` and await when needed.

        Raises:
            VersionAdvisoryError: when the lookup fails irrecoverably
                (network error AND no cache AND no offline fallback). The
                library_audit node catches this and surfaces an INFO
                finding per affected library.
        """
        ...


__all__ = [
    "AdvisoryResult",
    "VersionAdvisoryError",
    "VersionAdvisoryPort",
]
