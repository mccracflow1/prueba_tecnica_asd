"""Offline snapshot adapter for the library version audit.

Reads a curated JSON file shaped like:

    {
        "schema_version": "1",
        "snapshotted_at": "2026-06-01T00:00:00Z",
        "advisories": {
            "npm|lodash|4.17.20": {"advisory_ids": ["CVE-2021-23337"]},
            "pypi|django|2.1.0": {
                "advisory_ids": ["CVE-2019-19844"],
                "is_eol": true,
                "is_outdated": true,
                "latest_version": "4.2.0",
            }
        }
    }

Lookup is synchronous (`def lookup`, not `async def`) because reading a
small JSON file never justifies the async overhead. The protocol signature
accommodates both via `AdvisoryResult | Awaitable[AdvisoryResult]`.

This adapter is intentionally simple — no caching, no retries. It is the
*fallback* path; the live `OsvDevAdvisory` adapter owns the normal path.
"""
from __future__ import annotations

import json
from pathlib import Path

from git_diff_analyzer.domain.entities.library import Ecosystem
from git_diff_analyzer.domain.ports.version_advisory import (
    AdvisoryResult,
    VersionAdvisoryError,
)

# Supported snapshot schema version. Bump the constant when the shape
# changes incompatibly; older snapshots will then refuse to load.
SUPPORTED_SCHEMA_VERSION: str = "1"


class OfflineSnapshotAdvisory:
    """Lookup advisories from a static JSON snapshot.

    The snapshot is loaded once at construction; `lookup` is a pure
    dict read after that. Re-instantiating with a different path is the
    only way to change snapshots.

    Args:
        snapshot_path: Path to the JSON snapshot file.

    Raises:
        VersionAdvisoryError: when the file is missing or has an
            unsupported schema version.
    """

    def __init__(self, snapshot_path: Path) -> None:
        """Initialize with the path to the snapshot file.

        Args:
            snapshot_path: Absolute or relative path to the JSON snapshot.

        Raises:
            VersionAdvisoryError: when the file is missing or its
                schema_version does not match `SUPPORTED_SCHEMA_VERSION`.
        """
        self._path = snapshot_path
        self._data: dict[str, dict[str, object]] = {}
        self._load()

    def _load(self) -> None:
        """Read + parse the snapshot file.

        Raises:
            VersionAdvisoryError: when the file is missing, has an
                unsupported schema, or is not valid JSON.
        """
        if not self._path.exists():
            raise VersionAdvisoryError(
                f"offline snapshot not found: {self._path}"
            )
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise VersionAdvisoryError(
                f"offline snapshot {self._path} is not valid JSON: {exc}"
            ) from exc
        if not isinstance(raw, dict):
            raise VersionAdvisoryError(
                f"offline snapshot {self._path}: top-level JSON is not an object"
            )
        schema = raw.get("schema_version")
        if schema != SUPPORTED_SCHEMA_VERSION:
            raise VersionAdvisoryError(
                f"offline snapshot {self._path}: unsupported schema_version "
                f"{schema!r} (expected {SUPPORTED_SCHEMA_VERSION!r})"
            )
        advisories = raw.get("advisories")
        if not isinstance(advisories, dict):
            raise VersionAdvisoryError(
                f"offline snapshot {self._path}: 'advisories' is not an object"
            )
        # Narrow to dict-of-dicts to keep downstream access typed.
        self._data = {
            str(key): value
            for key, value in advisories.items()
            if isinstance(value, dict)
        }

    def lookup(
        self,
        *,
        ecosystem: Ecosystem,
        name: str,
        version: str,
    ) -> AdvisoryResult:
        """Return the advisory entry for `(ecosystem, name, version)`.

        Args:
            ecosystem: Ecosystem identifier.
            name: Package name.
            version: Package version.

        Returns:
            An `AdvisoryResult` with the snapshot's metadata for the
            requested triple, or an empty `AdvisoryResult` when the
            snapshot has no entry.
        """
        key = f"{ecosystem.value}|{name}|{version}"
        entry = self._data.get(key)
        if entry is None:
            entry = {}

        advisory_ids_raw = entry.get("advisory_ids")
        if isinstance(advisory_ids_raw, list):
            advisory_ids = [
                item for item in advisory_ids_raw if isinstance(item, str)
            ]
        else:
            advisory_ids = []

        latest_version_raw = entry.get("latest_version")
        latest_version = (
            latest_version_raw if isinstance(latest_version_raw, str) else None
        )

        return AdvisoryResult(
            ecosystem=ecosystem,
            name=name,
            version=version,
            advisory_ids=advisory_ids,
            is_eol=bool(entry.get("is_eol", False)),
            is_outdated=bool(entry.get("is_outdated", False)),
            latest_version=latest_version,
        )


__all__ = [
    "SUPPORTED_SCHEMA_VERSION",
    "OfflineSnapshotAdvisory",
]
