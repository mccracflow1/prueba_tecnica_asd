"""Tests for the `requirements.txt` parser."""
from __future__ import annotations

from pathlib import Path

from git_diff_analyzer.domain.entities.diff import ChangeKind, FileChange
from git_diff_analyzer.domain.entities.library import Ecosystem
from git_diff_analyzer.domain.ports.manifest_parser import ManifestParserPort
from git_diff_analyzer.infrastructure.manifests.pypi_requirements import (
    RequirementsParser,
)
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


class TestRequirementsParserProtocol:
    """`RequirementsParser` satisfies the protocol."""

    def test_satisfies_protocol(self) -> None:
        assert isinstance(RequirementsParser(), ManifestParserPort)
        assert RequirementsParser.ecosystem is Ecosystem.PYPI


class TestRequirementsParserMatches:
    """`matches` claims any `requirements*.txt`."""

    def test_matches_standard(self) -> None:
        assert RequirementsParser().matches(_change("requirements.txt")) is True

    def test_matches_dev_variant(self) -> None:
        assert RequirementsParser().matches(_change("requirements-dev.txt")) is True

    def test_matches_custom_suffix(self) -> None:
        assert RequirementsParser().matches(_change("requirements-prod.txt")) is True

    def test_does_not_match_unrelated(self) -> None:
        assert RequirementsParser().matches(_change("pyproject.toml")) is False
        assert RequirementsParser().matches(_change("setup.py")) is False


@skipif_no_git
class TestRequirementsParserParse:
    """`parse()` against the canonical requirements formats."""

    def test_pinned_versions_extracted(self, tmp_path: Path) -> None:
        content = (
            "requests==2.31.0\n"
            "django==4.2.0\n"
            "click>=8.0\n"
            "flask~=3.0\n"
            "\n"
            "# comment line\n"
            "-r other-requirements.txt\n"
            "-e .\n"
            "--hash=sha256:00000000000000000000000000000000 dummy\n"
        )
        repo, head = git_repo_with_manifest(
            tmp_path, "requirements.txt", content,
        )
        refs = RequirementsParser().parse(
            change=_change("requirements.txt"),
            repo=repo, base=head, head=head,
        )
        versions = {ref.name: ref.current_version for ref in refs}
        assert versions == {
            "requests": "2.31.0",
            "django": "4.2.0",
            "click": "8.0",
            "flask": "3.0",
        }

    def test_blank_and_comment_only_yields_empty(self, tmp_path: Path) -> None:
        repo, head = git_repo_with_manifest(
            tmp_path,
            "requirements.txt",
            "# just a comment\n\n",
        )
        refs = RequirementsParser().parse(
            change=_change("requirements.txt"),
            repo=repo, base=head, head=head,
        )
        assert refs == []

    def test_url_deps_are_skipped(self, tmp_path: Path) -> None:
        content = (
            "requests==2.31.0\n"
            "git+https://github.com/foo/bar.git@v1.0#egg=bar\n"
        )
        repo, head = git_repo_with_manifest(
            tmp_path, "requirements.txt", content,
        )
        refs = RequirementsParser().parse(
            change=_change("requirements.txt"),
            repo=repo, base=head, head=head,
        )
        assert [ref.name for ref in refs] == ["requests"]
