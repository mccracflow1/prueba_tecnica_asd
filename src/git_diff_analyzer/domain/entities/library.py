"""Library + Ecosystem value objects.

PR-3 already shipped a slim `LibraryRef` inside `domain/entities/review_report.py`
(because the renderer needed it to assemble a `ReviewReport`). PR-5 introduces
the ecosystem-aware surface — the `Ecosystem` enum plus a `ECOSYSTEM_FILE_HINTS`
map that the `ManifestParserRegistry` dispatches on.

We re-export `LibraryRef` here so consumers who think of "library data" can
import everything from one place:

    from git_diff_analyzer.domain.entities.library import Ecosystem, LibraryRef

Domain rule: NO framework deps.
"""
from __future__ import annotations

from enum import StrEnum

from git_diff_analyzer.domain.entities.review_report import LibraryRef  # re-export


class Ecosystem(StrEnum):
    """Closed set of package ecosystems the audit pipeline understands.

    The string values are the canonical identifiers `osv.dev` expects at its
    `https://api.osv.dev/v1/query` endpoint (after the small mapping defined
    in `infrastructure.advisories.osv_dev._osv_ecosystem`). Manifest parsers
    tag every emitted `LibraryRef` with one of these identifiers.
    """

    NPM = "npm"
    PYPI = "pypi"
    CARGO = "cargo"
    GO = "go"
    MAVEN = "maven"
    NUGET = "nuget"
    RUBYGEMS = "rubygems"


# File-path → ecosystem hint for the parser registry.
# Each parser owns a subset of these; the registry dispatches by glob match.
ECOSYSTEM_FILE_HINTS: dict[str, Ecosystem] = {
    "package.json": Ecosystem.NPM,
    "package-lock.json": Ecosystem.NPM,
    "pyproject.toml": Ecosystem.PYPI,
    "requirements.txt": Ecosystem.PYPI,
    "requirements-dev.txt": Ecosystem.PYPI,
    "uv.lock": Ecosystem.PYPI,
    "Cargo.toml": Ecosystem.CARGO,
    "Cargo.lock": Ecosystem.CARGO,
    "go.mod": Ecosystem.GO,
    "go.sum": Ecosystem.GO,
    "pom.xml": Ecosystem.MAVEN,
    "build.gradle": Ecosystem.MAVEN,
    "build.gradle.kts": Ecosystem.MAVEN,
    "*.csproj": Ecosystem.NUGET,
    "packages.lock.json": Ecosystem.NUGET,
    "Gemfile": Ecosystem.RUBYGEMS,
    "Gemfile.lock": Ecosystem.RUBYGEMS,
}


__all__ = ["ECOSYSTEM_FILE_HINTS", "Ecosystem", "LibraryRef"]
