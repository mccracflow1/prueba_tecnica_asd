"""Manifest parser registry — public surface.

`default_registry()` builds the canonical 8-parser set in deterministic
order. The order matters for the `ManifestParserRegistry.for_change`
dispatch: it returns the *first* matching parser. Putting more specific
parsers first (npm handles both `package.json` and `package-lock.json`)
keeps the dispatch stable across Python invocations.
"""
from __future__ import annotations

from git_diff_analyzer.domain.ports.manifest_parser import (
    ManifestParserError,
    ManifestParserPort,
    ManifestParserRegistry,
)
from git_diff_analyzer.infrastructure.manifests.cargo import CargoParser
from git_diff_analyzer.infrastructure.manifests.go import GoParser
from git_diff_analyzer.infrastructure.manifests.maven import MavenParser
from git_diff_analyzer.infrastructure.manifests.npm import NpmParser
from git_diff_analyzer.infrastructure.manifests.nuget import NuGetParser
from git_diff_analyzer.infrastructure.manifests.pypi_pyproject import (
    PyprojectParser,
)
from git_diff_analyzer.infrastructure.manifests.pypi_requirements import (
    RequirementsParser,
)
from git_diff_analyzer.infrastructure.manifests.ruby import RubyParser


def default_registry() -> ManifestParserRegistry:
    """Return a registry containing every supported parser.

    Returns:
        A `ManifestParserRegistry` with one parser per supported
        ecosystem in deterministic insertion order:
            npm, pypi (pyproject), pypi (requirements), cargo, go,
            maven, nuget, ruby.
    """
    return ManifestParserRegistry(
        parsers=[
            NpmParser(),
            PyprojectParser(),
            RequirementsParser(),
            CargoParser(),
            GoParser(),
            MavenParser(),
            NuGetParser(),
            RubyParser(),
        ]
    )


__all__ = [
    "CargoParser",
    "GoParser",
    "ManifestParserError",
    "ManifestParserPort",
    "ManifestParserRegistry",
    "MavenParser",
    "NpmParser",
    "NuGetParser",
    "PyprojectParser",
    "RequirementsParser",
    "RubyParser",
    "default_registry",
]
