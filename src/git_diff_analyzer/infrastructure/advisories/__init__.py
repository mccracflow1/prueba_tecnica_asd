"""Version advisory adapters.

Two adapters ship in v1:

- `OsvDevAdvisory` (live) — queries `https://api.osv.dev/v1/query` with
  TTL cache + tenacity retry/back-off + graceful degradation.
- `OfflineSnapshotAdvisory` (offline) — reads a curated JSON snapshot
  shipped under `infrastructure/advisories/snapshots/`. Used as the
  fallback when the live API is unreachable.

Both implement the `VersionAdvisoryPort` protocol from
`git_diff_analyzer.domain.ports.version_advisory`.
"""
from git_diff_analyzer.infrastructure.advisories.offline_snapshot import (
    SUPPORTED_SCHEMA_VERSION,
    OfflineSnapshotAdvisory,
)
from git_diff_analyzer.infrastructure.advisories.osv_dev import (
    DEFAULT_TIMEOUT_SECONDS,
    DEFAULT_TTL_SECONDS,
    MAX_ATTEMPTS,
    OSV_URL,
    OsvDevAdvisory,
)

__all__ = [
    "DEFAULT_TIMEOUT_SECONDS",
    "DEFAULT_TTL_SECONDS",
    "MAX_ATTEMPTS",
    "OSV_URL",
    "SUPPORTED_SCHEMA_VERSION",
    "OfflineSnapshotAdvisory",
    "OsvDevAdvisory",
]
