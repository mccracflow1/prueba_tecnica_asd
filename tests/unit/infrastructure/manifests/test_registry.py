"""Tests for `ManifestParserRegistry` and `default_registry`."""
from __future__ import annotations

from git_diff_analyzer.domain.entities.diff import ChangeKind, FileChange
from git_diff_analyzer.domain.entities.library import Ecosystem
from git_diff_analyzer.infrastructure.manifests import (
    CargoParser,
    GoParser,
    MavenParser,
    NpmParser,
    NuGetParser,
    PyprojectParser,
    RequirementsParser,
    RubyParser,
    default_registry,
)
from git_diff_analyzer.infrastructure.manifests.npm import NpmParser as Npm  # noqa: F401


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


class TestDefaultRegistry:
    """`default_registry()` returns the full 8-parser set in order."""

    def test_returns_eight_parsers(self) -> None:
        registry = default_registry()
        assert len(registry.parsers) == 8

    def test_first_match_is_npm(self) -> None:
        registry = default_registry()
        first = registry.for_change(_change("package.json"))
        assert isinstance(first, NpmParser)

    def test_pyproject_dispatches_to_pyproject_parser(self) -> None:
        registry = default_registry()
        parser = registry.for_change(_change("pyproject.toml"))
        assert isinstance(parser, PyprojectParser)

    def test_requirements_txt_dispatches_to_requirements_parser(self) -> None:
        registry = default_registry()
        parser = registry.for_change(_change("requirements.txt"))
        assert isinstance(parser, RequirementsParser)

    def test_cargo_toml_dispatches_to_cargo_parser(self) -> None:
        registry = default_registry()
        parser = registry.for_change(_change("Cargo.toml"))
        assert isinstance(parser, CargoParser)

    def test_go_mod_dispatches_to_go_parser(self) -> None:
        registry = default_registry()
        parser = registry.for_change(_change("go.mod"))
        assert isinstance(parser, GoParser)

    def test_pom_xml_dispatches_to_maven_parser(self) -> None:
        registry = default_registry()
        parser = registry.for_change(_change("pom.xml"))
        assert isinstance(parser, MavenParser)

    def test_csproj_dispatches_to_nuget_parser(self) -> None:
        registry = default_registry()
        parser = registry.for_change(_change("MyApp.csproj"))
        assert isinstance(parser, NuGetParser)

    def test_gemfile_dispatches_to_ruby_parser(self) -> None:
        registry = default_registry()
        parser = registry.for_change(_change("Gemfile"))
        assert isinstance(parser, RubyParser)


class TestRegistryDispatch:
    """`for_change` returns `None` for unsupported files."""

    def test_unsupported_returns_none(self) -> None:
        registry = default_registry()
        assert registry.for_change(_change("build.zig")) is None
        assert registry.for_change(_change("README.md")) is None

    def test_parsers_property_is_immutable_tuple(self) -> None:
        registry = default_registry()
        parsers = registry.parsers
        assert isinstance(parsers, tuple)
        # Insertion order must match the default_registry() body.
        ecosystems = [parser.ecosystem for parser in parsers]
        assert ecosystems == [
            Ecosystem.NPM,
            Ecosystem.PYPI,  # PyprojectParser
            Ecosystem.PYPI,  # RequirementsParser
            Ecosystem.CARGO,
            Ecosystem.GO,
            Ecosystem.MAVEN,
            Ecosystem.NUGET,
            Ecosystem.RUBYGEMS,
        ]
