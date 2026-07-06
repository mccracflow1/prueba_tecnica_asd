"""Tests for the `pyproject.toml` parser."""
from __future__ import annotations

from pathlib import Path

import pytest

from git_diff_analyzer.domain.entities.diff import ChangeKind, FileChange
from git_diff_analyzer.domain.entities.library import Ecosystem
from git_diff_analyzer.domain.ports.manifest_parser import (
    ManifestParserError,
    ManifestParserPort,
)
from git_diff_analyzer.infrastructure.manifests.pypi_pyproject import (
    PyprojectParser,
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


class TestPyprojectParserProtocol:
    """`PyprojectParser` satisfies the protocol."""

    def test_satisfies_protocol(self) -> None:
        assert isinstance(PyprojectParser(), ManifestParserPort)
        assert PyprojectParser.ecosystem is Ecosystem.PYPI


class TestPyprojectParserMatches:
    """`matches` only claims `pyproject.toml`."""

    def test_matches_pyproject(self) -> None:
        assert PyprojectParser().matches(_change("pyproject.toml")) is True

    def test_does_not_match_other(self) -> None:
        assert PyprojectParser().matches(_change("setup.py")) is False
        assert PyprojectParser().matches(_change("requirements.txt")) is False


@skipif_no_git
class TestPyprojectParserPep621:
    """PEP 621 `[project]` dependency tables."""

    def test_project_dependencies_extracted(self, tmp_path: Path) -> None:
        content = (
            "[project]\n"
            'name = "demo"\n'
            "dependencies = [\n"
            '  "requests>=2.31",\n'
            '  "click~=8.0",\n'
            '  "django==4.2.0",\n'
            "]\n"
        )
        repo, head = git_repo_with_manifest(
            tmp_path, "pyproject.toml", content,
        )
        refs = PyprojectParser().parse(
            change=_change("pyproject.toml"),
            repo=repo, base=head, head=head,
        )
        versions = {ref.name: ref.current_version for ref in refs}
        assert versions == {
            "requests": "2.31",
            "click": "8.0",
            "django": "4.2.0",
        }

    def test_markers_and_extras_stripped(self, tmp_path: Path) -> None:
        content = (
            "[project]\n"
            'name = "demo"\n'
            'dependencies = ["requests[security]>=2.31; python_version >= \\"3.10\\""]\n'
        )
        repo, head = git_repo_with_manifest(
            tmp_path, "pyproject.toml", content,
        )
        refs = PyprojectParser().parse(
            change=_change("pyproject.toml"),
            repo=repo, base=head, head=head,
        )
        assert len(refs) == 1
        assert refs[0].name == "requests"
        assert refs[0].current_version == "2.31"

    def test_optional_dependencies_collected(self, tmp_path: Path) -> None:
        content = (
            "[project]\n"
            'name = "demo"\n'
            'dependencies = ["a>=1.0"]\n'
            "[project.optional-dependencies]\n"
            'dev = ["b==2.0", "c~=3.0"]\n'
            "test = ['d==4.0']\n"
        )
        repo, head = git_repo_with_manifest(
            tmp_path, "pyproject.toml", content,
        )
        refs = PyprojectParser().parse(
            change=_change("pyproject.toml"),
            repo=repo, base=head, head=head,
        )
        assert {ref.name for ref in refs} == {"a", "b", "c", "d"}


@skipif_no_git
class TestPyprojectParserPoetry:
    """Poetry `[tool.poetry.dependencies]` tables."""

    def test_poetry_table_with_inline_version(self, tmp_path: Path) -> None:
        content = (
            "[tool.poetry]\n"
            'name = "demo"\n'
            "[tool.poetry.dependencies]\n"
            'python = "^3.10"\n'
            'requests = "^2.31"\n'
            'django = { version = "^4.2" }\n'
        )
        repo, head = git_repo_with_manifest(
            tmp_path, "pyproject.toml", content,
        )
        refs = PyprojectParser().parse(
            change=_change("pyproject.toml"),
            repo=repo, base=head, head=head,
        )
        # The parser extracts every entry under [tool.poetry.dependencies],
        # including `python` (a runtime version constraint, but our v1
        # parser doesn't try to disambiguate runtime markers from real
        # dependencies — the advisory lookup will just be a no-op for
        # `python` because osv.dev knows no such package).
        names = {ref.name for ref in refs}
        assert "requests" in names
        assert "django" in names


@skipif_no_git
class TestPyprojectParserEdgeCases:
    """Edge cases — invalid TOML, empty deps, dedupe."""

    def test_invalid_toml_raises(self, tmp_path: Path) -> None:
        repo, head = git_repo_with_manifest(
            tmp_path, "pyproject.toml", "this is = not valid = toml",
        )
        with pytest.raises(ManifestParserError):
            PyprojectParser().parse(
                change=_change("pyproject.toml"),
                repo=repo, base=head, head=head,
            )

    def test_dedupe_between_pep621_and_poetry(self, tmp_path: Path) -> None:
        content = (
            "[project]\n"
            'name = "demo"\n'
            'dependencies = ["requests>=2.31"]\n'
            "[tool.poetry.dependencies]\n"
            'requests = "^2.31"\n'
        )
        repo, head = git_repo_with_manifest(
            tmp_path, "pyproject.toml", content,
        )
        refs = PyprojectParser().parse(
            change=_change("pyproject.toml"),
            repo=repo, base=head, head=head,
        )
        assert len(refs) == 1
        assert refs[0].name == "requests"

    def test_empty_pyproject_yields_empty_list(self, tmp_path: Path) -> None:
        repo, head = git_repo_with_manifest(
            tmp_path, "pyproject.toml", "[project]\nname = 'demo'\n",
        )
        refs = PyprojectParser().parse(
            change=_change("pyproject.toml"),
            repo=repo, base=head, head=head,
        )
        assert refs == []
