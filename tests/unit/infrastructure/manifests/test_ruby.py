"""Tests for the Ruby Gemfile / Gemfile.lock parser."""
from __future__ import annotations

from pathlib import Path

from git_diff_analyzer.domain.entities.diff import ChangeKind, FileChange
from git_diff_analyzer.domain.entities.library import Ecosystem
from git_diff_analyzer.domain.ports.manifest_parser import ManifestParserPort
from git_diff_analyzer.infrastructure.manifests.ruby import RubyParser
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


class TestRubyParserProtocol:
    """`RubyParser` satisfies the protocol."""

    def test_satisfies_protocol(self) -> None:
        assert isinstance(RubyParser(), ManifestParserPort)
        assert RubyParser.ecosystem is Ecosystem.RUBYGEMS


class TestRubyParserMatches:
    """`matches` claims `Gemfile` and `Gemfile.lock`."""

    def test_matches(self) -> None:
        assert RubyParser().matches(_change("Gemfile")) is True
        assert RubyParser().matches(_change("Gemfile.lock")) is True
        assert RubyParser().matches(_change("package.json")) is False


@skipif_no_git
class TestRubyParserGemfile:
    """`Gemfile` parsing — `gem "name", "version"` lines."""

    def test_versions_with_operators_stripped(self, tmp_path: Path) -> None:
        content = (
            "source 'https://rubygems.org'\n"
            "\n"
            "gem 'rails', '~> 7.0.4'\n"
            'gem "pg", ">= 1.5"\n'
            'gem "puma", "~> 6.0"\n'
            'gem "bootsnap", ">= 1.4.4", require: false\n'
        )
        repo, head = git_repo_with_manifest(
            tmp_path, "Gemfile", content,
        )
        refs = RubyParser().parse(
            change=_change("Gemfile"),
            repo=repo, base=head, head=head,
        )
        versions = {ref.name: ref.current_version for ref in refs}
        assert versions == {
            "rails": "7.0.4",
            "pg": "1.5",
            "puma": "6.0",
            "bootsnap": "1.4.4",
        }

    def test_gem_without_version_is_skipped(self, tmp_path: Path) -> None:
        content = (
            "source 'https://rubygems.org'\n"
            "gem 'rails'\n"  # no version → skip
            "gem 'pg', '>= 1.5'\n"
        )
        repo, head = git_repo_with_manifest(
            tmp_path, "Gemfile", content,
        )
        refs = RubyParser().parse(
            change=_change("Gemfile"),
            repo=repo, base=head, head=head,
        )
        assert {ref.name for ref in refs} == {"pg"}


@skipif_no_git
class TestRubyParserLockfile:
    """`Gemfile.lock` parsing — `name (version)` lines."""

    def test_lockfile_lines(self, tmp_path: Path) -> None:
        content = (
            "GEM\n"
            "  remote: https://rubygems.org/\n"
            "  specs:\n"
            "    actionpack (7.0.4)\n"
            "    actionview (7.0.4)\n"
            "    rails (7.0.4)\n"
            "\n"
            "PLATFORMS\n"
            "  ruby\n"
            "\n"
            "DEPENDENCIES\n"
            "  rails\n"
        )
        repo, head = git_repo_with_manifest(
            tmp_path, "Gemfile.lock", content,
        )
        refs = RubyParser().parse(
            change=_change("Gemfile.lock"),
            repo=repo, base=head, head=head,
        )
        assert {ref.name: ref.current_version for ref in refs} == {
            "actionpack": "7.0.4",
            "actionview": "7.0.4",
            "rails": "7.0.4",
        }
