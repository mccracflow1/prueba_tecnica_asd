"""Tests for the Cargo manifest parser."""
from __future__ import annotations

from pathlib import Path

import pytest

from git_diff_analyzer.domain.entities.diff import ChangeKind, FileChange
from git_diff_analyzer.domain.entities.library import Ecosystem
from git_diff_analyzer.domain.ports.manifest_parser import (
    ManifestParserError,
    ManifestParserPort,
)
from git_diff_analyzer.infrastructure.manifests.cargo import CargoParser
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


class TestCargoParserProtocol:
    """`CargoParser` satisfies the protocol."""

    def test_satisfies_protocol(self) -> None:
        assert isinstance(CargoParser(), ManifestParserPort)
        assert CargoParser.ecosystem is Ecosystem.CARGO


class TestCargoParserMatches:
    """`matches` claims `Cargo.toml` and `Cargo.lock`."""

    def test_matches_toml(self) -> None:
        assert CargoParser().matches(_change("Cargo.toml")) is True

    def test_matches_lock(self) -> None:
        assert CargoParser().matches(_change("Cargo.lock")) is True

    def test_does_not_match_unrelated(self) -> None:
        assert CargoParser().matches(_change("package.json")) is False


@skipif_no_git
class TestCargoParserToml:
    """`Cargo.toml` parsing — dep sections + inline tables."""

    def test_dependencies_with_bare_version(self, tmp_path: Path) -> None:
        content = (
            "[package]\n"
            'name = "demo"\n'
            "version = \"0.1.0\"\n"
            "[dependencies]\n"
            'serde = "1.0"\n'
            'tokio = { version = "1.32", features = ["full"] }\n'
            "[dev-dependencies]\n"
            'mockall = "0.11"\n'
        )
        repo, head = git_repo_with_manifest(
            tmp_path, "Cargo.toml", content,
        )
        refs = CargoParser().parse(
            change=_change("Cargo.toml"),
            repo=repo, base=head, head=head,
        )
        versions = {ref.name: ref.current_version for ref in refs}
        assert versions == {"serde": "1.0", "tokio": "1.32", "mockall": "0.11"}

    def test_path_dep_without_version_is_skipped(self, tmp_path: Path) -> None:
        content = (
            "[package]\n"
            'name = "demo"\n'
            'version = "0.1.0"\n'
            "[dependencies]\n"
            'serde = "1.0"\n'
            'local_lib = { path = "../local" }\n'
        )
        repo, head = git_repo_with_manifest(
            tmp_path, "Cargo.toml", content,
        )
        refs = CargoParser().parse(
            change=_change("Cargo.toml"),
            repo=repo, base=head, head=head,
        )
        assert {ref.name for ref in refs} == {"serde"}

    def test_invalid_toml_raises(self, tmp_path: Path) -> None:
        repo, head = git_repo_with_manifest(
            tmp_path, "Cargo.toml", "this is not = valid toml",
        )
        with pytest.raises(ManifestParserError):
            CargoParser().parse(
                change=_change("Cargo.toml"),
                repo=repo, base=head, head=head,
            )


@skipif_no_git
class TestCargoParserLock:
    """`Cargo.lock` parsing — packages list."""

    def test_packages_deduped_by_name(self, tmp_path: Path) -> None:
        content = (
            "version = 3\n"
            "[[package]]\n"
            'name = "demo"\n'
            'version = "0.1.0"\n'
            "[[package]]\n"
            'name = "serde"\n'
            'version = "1.0.0"\n'
            'source = "registry+https://github.com/rust-lang/crates.io-index"\n'
            "[[package]]\n"
            'name = "tokio"\n'
            'version = "1.32.0"\n'
            'source = "registry+https://github.com/rust-lang/crates.io-index"\n'
            "[[package]]\n"
            'name = "serde"\n'  # duplicate → dedup
            'version = "1.0.0"\n'
            'source = "registry+https://github.com/rust-lang/crates.io-index"\n'
        )
        repo, head = git_repo_with_manifest(
            tmp_path, "Cargo.lock", content,
        )
        refs = CargoParser().parse(
            change=_change("Cargo.lock"),
            repo=repo, base=head, head=head,
        )
        # `demo` (workspace member) has no `source` field and is skipped.
        assert {ref.name for ref in refs} == {"serde", "tokio"}
