"""Tests for the offline snapshot advisory adapter."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from git_diff_analyzer.domain.entities.library import Ecosystem
from git_diff_analyzer.domain.ports.version_advisory import VersionAdvisoryError
from git_diff_analyzer.infrastructure.advisories.offline_snapshot import (
    OfflineSnapshotAdvisory,
)


def _write_snapshot(path: Path, body: dict[str, object]) -> None:
    """Write `body` as the snapshot at `path`."""
    path.write_text(json.dumps(body), encoding="utf-8")


class TestOfflineSnapshotLoad:
    """`OfflineSnapshotAdvisory` validates the snapshot at construction."""

    def test_missing_snapshot_raises(self, tmp_path: Path) -> None:
        with pytest.raises(VersionAdvisoryError) as exc_info:
            OfflineSnapshotAdvisory(tmp_path / "missing.json")
        assert "not found" in str(exc_info.value)

    def test_unsupported_schema_raises(self, tmp_path: Path) -> None:
        path = tmp_path / "snapshot.json"
        _write_snapshot(path, {"schema_version": "99"})
        with pytest.raises(VersionAdvisoryError) as exc_info:
            OfflineSnapshotAdvisory(path)
        assert "unsupported schema_version" in str(exc_info.value)

    def test_invalid_json_raises(self, tmp_path: Path) -> None:
        path = tmp_path / "snapshot.json"
        path.write_text("not valid json", encoding="utf-8")
        with pytest.raises(VersionAdvisoryError):
            OfflineSnapshotAdvisory(path)


class TestOfflineSnapshotLookup:
    """`lookup` returns the snapshot's metadata for known keys."""

    def test_returns_advisory_ids_and_eol(self, tmp_path: Path) -> None:
        path = tmp_path / "snapshot.json"
        _write_snapshot(
            path,
            {
                "schema_version": "1",
                "snapshotted_at": "2026-06-01T00:00:00Z",
                "advisories": {
                    "pypi|django|2.1.0": {
                        "advisory_ids": ["CVE-2019-19844"],
                        "is_eol": True,
                        "is_outdated": True,
                        "latest_version": "4.2.0",
                    }
                },
            },
        )
        adapter = OfflineSnapshotAdvisory(path)

        result = adapter.lookup(
            ecosystem=Ecosystem.PYPI,
            name="django",
            version="2.1.0",
        )
        assert result.advisory_ids == ["CVE-2019-19844"]
        assert result.is_eol is True
        assert result.is_outdated is True
        assert result.latest_version == "4.2.0"

    def test_unknown_key_returns_empty(self, tmp_path: Path) -> None:
        path = tmp_path / "snapshot.json"
        _write_snapshot(
            path,
            {
                "schema_version": "1",
                "advisories": {
                    "pypi|django|2.1.0": {"advisory_ids": ["CVE-x"]},
                },
            },
        )
        adapter = OfflineSnapshotAdvisory(path)

        result = adapter.lookup(
            ecosystem=Ecosystem.PYPI,
            name="flask",
            version="1.0",
        )
        assert result.advisory_ids == []
        assert result.is_eol is False
        assert result.is_outdated is False
        assert result.latest_version is None

    def test_partial_entry_fills_defaults(self, tmp_path: Path) -> None:
        path = tmp_path / "snapshot.json"
        _write_snapshot(
            path,
            {
                "schema_version": "1",
                "advisories": {
                    "npm|lodash|4.17.20": {"advisory_ids": ["CVE-2021-23337"]},
                },
            },
        )
        adapter = OfflineSnapshotAdvisory(path)
        result = adapter.lookup(
            ecosystem=Ecosystem.NPM,
            name="lodash",
            version="4.17.20",
        )
        assert result.advisory_ids == ["CVE-2021-23337"]
        assert result.is_eol is False
        assert result.is_outdated is False
        assert result.latest_version is None
