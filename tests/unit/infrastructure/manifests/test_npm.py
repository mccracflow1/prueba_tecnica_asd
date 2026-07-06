"""Tests for the npm manifest parser (`NpmParser`)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from git_diff_analyzer.domain.entities.diff import ChangeKind, FileChange
from git_diff_analyzer.domain.entities.library import Ecosystem
from git_diff_analyzer.domain.ports.manifest_parser import (
    ManifestParserError,
    ManifestParserPort,
)
from git_diff_analyzer.infrastructure.manifests.npm import NpmParser
from tests.unit.infrastructure.manifests._helpers import (
    git_repo_with_manifest,
    skipif_no_git,
)


def _change(path: str) -> FileChange:
    """Build a `FileChange` for `path`."""
    return FileChange(
        path=path,
        kind=ChangeKind.MODIFIED,
        insertions=0,
        deletions=0,
        is_binary=False,
        hunks=[],
    )


class TestNpmParserProtocol:
    """`NpmParser` satisfies the `ManifestParserPort` protocol."""

    def test_satisfies_protocol(self) -> None:
        assert isinstance(NpmParser(), ManifestParserPort)
        assert NpmParser.ecosystem is Ecosystem.NPM


class TestNpmParserMatches:
    """`matches` claims `package.json` and `package-lock.json` only."""

    def test_matches_package_json(self) -> None:
        assert NpmParser().matches(_change("package.json")) is True

    def test_matches_package_lock_json(self) -> None:
        assert NpmParser().matches(_change("package-lock.json")) is True

    def test_matches_nested_package_json(self) -> None:
        assert NpmParser().matches(_change("frontend/package.json")) is True

    def test_does_not_match_unrelated(self) -> None:
        assert NpmParser().matches(_change("pyproject.toml")) is False
        assert NpmParser().matches(_change("README.md")) is False


@skipif_no_git
class TestNpmParserPackageJson:
    """`parse()` against `package.json` content."""

    def test_dependencies_are_extracted_with_stripped_versions(
        self, tmp_path: Path,
    ) -> None:
        content = json.dumps(
            {
                "name": "demo",
                "dependencies": {
                    "requests": "^2.31.0",
                    "lodash": "~4.17.20",
                },
                "devDependencies": {
                    "vitest": ">=1.0.0",
                },
            }
        )
        repo, head = git_repo_with_manifest(
            tmp_path, "package.json", content + "\n",
        )

        refs = NpmParser().parse(
            change=_change("package.json"),
            repo=repo,
            base=head,
            head=head,
        )
        by_name = {ref.name: ref for ref in refs}
        assert set(by_name) == {"requests", "lodash", "vitest"}
        assert by_name["requests"].current_version == "2.31.0"
        assert by_name["lodash"].current_version == "4.17.20"
        assert by_name["vitest"].current_version == "1.0.0"
        assert by_name["requests"].ecosystem == "npm"
        assert by_name["requests"].manifest_path == "package.json"

    def test_optional_and_peer_sections_extracted(self, tmp_path: Path) -> None:
        content = json.dumps(
            {
                "dependencies": {"a": "1.0.0"},
                "peerDependencies": {"b": "2.0.0"},
                "optionalDependencies": {"c": "3.0.0"},
            }
        )
        repo, head = git_repo_with_manifest(
            tmp_path, "package.json", content + "\n",
        )

        refs = NpmParser().parse(
            change=_change("package.json"),
            repo=repo, base=head, head=head,
        )
        assert {ref.name for ref in refs} == {"a", "b", "c"}

    def test_empty_dependencies_returns_empty_list(self, tmp_path: Path) -> None:
        repo, head = git_repo_with_manifest(
            tmp_path,
            "package.json",
            json.dumps({"name": "demo"}) + "\n",
        )
        refs = NpmParser().parse(
            change=_change("package.json"),
            repo=repo, base=head, head=head,
        )
        assert refs == []

    def test_deduplicates_across_sections(self, tmp_path: Path) -> None:
        content = json.dumps(
            {
                "dependencies": {"a": "1.0.0"},
                "devDependencies": {"a": "1.0.0"},
            }
        )
        repo, head = git_repo_with_manifest(
            tmp_path, "package.json", content + "\n",
        )
        refs = NpmParser().parse(
            change=_change("package.json"),
            repo=repo, base=head, head=head,
        )
        assert len(refs) == 1
        assert refs[0].name == "a"

    def test_invalid_json_raises(self, tmp_path: Path) -> None:
        repo, head = git_repo_with_manifest(
            tmp_path, "package.json", "{not valid json",
        )
        with pytest.raises(ManifestParserError) as exc_info:
            NpmParser().parse(
                change=_change("package.json"),
                repo=repo, base=head, head=head,
            )
        assert "invalid JSON" in str(exc_info.value)


@skipif_no_git
class TestNpmParserPackageLockV2:
    """`parse()` against `package-lock.json` v2/v3 shape."""

    def test_packages_map_yields_one_ref_per_package(self, tmp_path: Path) -> None:
        content = json.dumps(
            {
                "lockfileVersion": 3,
                "packages": {
                    "": {"name": "demo", "version": "1.0.0"},
                    "node_modules/lodash": {
                        "name": "lodash",
                        "version": "4.17.20",
                    },
                    "node_modules/axios": {
                        "name": "axios",
                        "version": "1.6.0",
                    },
                },
            }
        )
        repo, head = git_repo_with_manifest(
            tmp_path, "package-lock.json", content + "\n",
        )
        refs = NpmParser().parse(
            change=_change("package-lock.json"),
            repo=repo, base=head, head=head,
        )
        assert {ref.name for ref in refs} == {"lodash", "axios"}
        versions = {ref.name: ref.current_version for ref in refs}
        assert versions == {"lodash": "4.17.20", "axios": "1.6.0"}

    def test_nested_node_modules_uses_last_path_segment(self, tmp_path: Path) -> None:
        content = json.dumps(
            {
                "lockfileVersion": 3,
                "packages": {
                    "node_modules/a/node_modules/b": {
                        "version": "0.5.0",
                    },
                },
            }
        )
        repo, head = git_repo_with_manifest(
            tmp_path, "package-lock.json", content + "\n",
        )
        refs = NpmParser().parse(
            change=_change("package-lock.json"),
            repo=repo, base=head, head=head,
        )
        assert len(refs) == 1
        assert refs[0].name == "b"
        assert refs[0].current_version == "0.5.0"


@skipif_no_git
class TestNpmParserPackageLockV1:
    """`parse()` against the v1 `dependencies` tree."""

    def test_walks_recursive_dependencies(self, tmp_path: Path) -> None:
        content = json.dumps(
            {
                "lockfileVersion": 1,
                "dependencies": {
                    "lodash": {
                        "version": "4.17.20",
                        "dependencies": {
                            "nested": {"version": "1.0.0"},
                        },
                    },
                    "axios": {"version": "1.6.0"},
                },
            }
        )
        repo, head = git_repo_with_manifest(
            tmp_path, "package-lock.json", content + "\n",
        )
        refs = NpmParser().parse(
            change=_change("package-lock.json"),
            repo=repo, base=head, head=head,
        )
        names = {ref.name for ref in refs}
        # Both top-level and nested deps surface, deduped by name.
        assert "lodash" in names
        assert "axios" in names
        assert "nested" in names
