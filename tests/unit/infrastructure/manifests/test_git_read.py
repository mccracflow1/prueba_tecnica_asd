"""Tests for the shared `git show` helper used by every manifest parser."""
from __future__ import annotations

from pathlib import Path

import pytest

from git_diff_analyzer.domain.ports.manifest_parser import ManifestParserError
from git_diff_analyzer.infrastructure.manifests._git import read_file_at
from tests.unit.infrastructure.manifests._helpers import (
    git_repo_with_manifest,
    skipif_no_git,
)


@skipif_no_git
class TestReadFileAt:
    """`read_file_at` shells out to `git show <ref>:<path>`."""

    def test_returns_manifest_content(self, tmp_path: Path) -> None:
        repo, head = git_repo_with_manifest(
            tmp_path,
            "package.json",
            '{"name": "demo", "version": "0.1.0"}\n',
        )
        assert read_file_at(repo, head, "package.json") == (
            '{"name": "demo", "version": "0.1.0"}\n'
        )

    def test_missing_path_raises(self, tmp_path: Path) -> None:
        repo, head = git_repo_with_manifest(
            tmp_path,
            "package.json",
            '{"name": "demo"}\n',
        )
        with pytest.raises(ManifestParserError) as exc_info:
            read_file_at(repo, head, "does-not-exist.json")
        assert "git show" in str(exc_info.value)

    def test_invalid_ref_raises(self, tmp_path: Path) -> None:
        repo, _ = git_repo_with_manifest(
            tmp_path,
            "package.json",
            '{"name": "demo"}\n',
        )
        with pytest.raises(ManifestParserError):
            read_file_at(repo, "definitely-not-a-ref", "package.json")

    def test_missing_repo_raises(self, tmp_path: Path) -> None:
        with pytest.raises(ManifestParserError) as exc_info:
            read_file_at(tmp_path / "no-such-repo", "HEAD", "package.json")
        assert "does not exist" in str(exc_info.value)
