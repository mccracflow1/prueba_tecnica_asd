"""`pyproject.toml` parser (PEP 621 + Poetry).

Reads:
- `[project].dependencies`
- `[project].optional-dependencies.*`
- `[tool.poetry.dependencies]` (Poetry projects)

PEP 508 markers (`; python_version < "3.10"`) are stripped along with the
version specifier so the resulting `LibraryRef` carries only the bare
version. PEP 440 operator stripping happens via
`strip_version_specifier` (single-pass), so `>=1.2.3` → `1.2.3`.

Notes:
- The parser intentionally ignores extras + URL dependencies. Extras are
  resolved by pip at install time; URL deps don't carry a version to audit.
"""
from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any

from git_diff_analyzer.domain.entities.diff import FileChange
from git_diff_analyzer.domain.entities.library import Ecosystem, LibraryRef
from git_diff_analyzer.domain.ports.manifest_parser import (
    ManifestParserError,
    ManifestParserPort,
)
from git_diff_analyzer.infrastructure.manifests._git import read_file_at
from git_diff_analyzer.infrastructure.manifests._helpers import (
    make_library_ref,
    strip_version_specifier,
)

# `name[extras]==version` or `name>=version` — the canonical PEP 508 form
# (without the environment marker). Extras and markers are stripped first.
_VERSION_LINE_RE = re.compile(
    r"""
    ^\s*
    (?P<name>[A-Za-z0-9][A-Za-z0-9_.\-]*)
    (?:\[[^\]]*\])?               # optional extras
    \s*
    (?P<spec>[^;\s]+)?             # optional version spec
    \s*
    (?:;.*)?                      # optional environment marker
    \s*$
    """,
    re.VERBOSE,
)


def _split_requirement(line: str) -> tuple[str, str] | None:
    """Split a single PEP 508 requirement line into `(name, version)`.

    Args:
        line: A non-comment, non-blank requirement line.

    Returns:
        A `(name, bare_version)` tuple, or `None` when the line is
        malformed (e.g. a path / URL / VCS dep we can't audit).
    """
    match = _VERSION_LINE_RE.match(line)
    if match is None:
        return None
    name = match.group("name")
    spec = match.group("spec") or ""
    # `==1.2.3` → `1.2.3`, `>=1.2.3` → `1.2.3`. `~=`, `===`, `!=` all
    # handled the same way via the prefix-strip helper.
    bare_version = strip_version_specifier(spec) if spec else ""
    return name, bare_version


class PyprojectParser:
    """Parser for `pyproject.toml` (PEP 621 + Poetry)."""

    ecosystem: Ecosystem = Ecosystem.PYPI

    def matches(self, change: FileChange) -> bool:
        """Return True for `pyproject.toml` (basename match).

        Args:
            change: The changed file.

        Returns:
            True when the file's basename is `pyproject.toml`.
        """
        return Path(change.path).name == "pyproject.toml"

    def parse(
        self,
        *,
        change: FileChange,
        repo: Path,
        base: str,
        head: str,
    ) -> list[LibraryRef]:
        """Parse `pyproject.toml` and return `LibraryRef` entries.

        Args:
            change: The `FileChange` describing the manifest.
            repo: Absolute path to the git working tree.
            base: Base ref (unused — pyproject is read at `head`).
            head: Head ref to read the manifest from.

        Returns:
            List of `LibraryRef` entries from `[project].dependencies`,
            `[project].optional-dependencies.*`, and
            `[tool.poetry.dependencies]`.

        Raises:
            ManifestParserError: when the TOML is malformed or cannot be read.
        """
        _ = base
        content = read_file_at(repo, head, change.path)
        try:
            data = tomllib.loads(content)
        except tomllib.TOMLDecodeError as exc:
            raise ManifestParserError(
                f"pyproject: invalid TOML in {change.path}: {exc}"
            ) from exc

        refs: list[LibraryRef] = []
        seen: set[str] = set()

        project = data.get("project")
        if isinstance(project, dict):
            refs.extend(self._collect_pep621(project, change.path, seen))
        tool = data.get("tool")
        if isinstance(tool, dict):
            poetry = tool.get("poetry")
            if isinstance(poetry, dict):
                refs.extend(self._collect_poetry(poetry, change.path, seen))

        return refs

    @staticmethod
    def _collect_pep621(
        project: dict[str, Any],
        manifest_path: str,
        seen: set[str],
    ) -> list[LibraryRef]:
        """Collect deps from a PEP 621 `[project]` table.

        Args:
            project: The `[project]` table.
            manifest_path: For attribution.
            seen: Set of names already collected (dedupe across both formats).

        Returns:
            `LibraryRef` list.
        """
        refs: list[LibraryRef] = []

        deps = project.get("dependencies")
        if isinstance(deps, list):
            for entry in deps:
                if not isinstance(entry, str):
                    continue
                parsed = _split_requirement(entry)
                if parsed is None:
                    continue
                name, version = parsed
                if not name or not version or name in seen:
                    continue
                seen.add(name)
                refs.append(
                    make_library_ref(
                        ecosystem=Ecosystem.PYPI,
                        name=name,
                        version=version,
                        manifest_path=manifest_path,
                    )
                )

        optional = project.get("optional-dependencies")
        if isinstance(optional, dict):
            for extras in optional.values():
                if not isinstance(extras, list):
                    continue
                for entry in extras:
                    if not isinstance(entry, str):
                        continue
                    parsed = _split_requirement(entry)
                    if parsed is None:
                        continue
                    name, version = parsed
                    if not name or not version or name in seen:
                        continue
                    seen.add(name)
                    refs.append(
                        make_library_ref(
                            ecosystem=Ecosystem.PYPI,
                            name=name,
                            version=version,
                            manifest_path=manifest_path,
                        )
                    )
        return refs

    @staticmethod
    def _collect_poetry(
        poetry: dict[str, Any],
        manifest_path: str,
        seen: set[str],
    ) -> list[LibraryRef]:
        """Collect deps from a `[tool.poetry.dependencies]` table.

        Args:
            poetry: The `[tool.poetry]` table.
            manifest_path: For attribution.
            seen: Set of names already collected.

        Returns:
            `LibraryRef` list.
        """
        refs: list[LibraryRef] = []
        deps = poetry.get("dependencies")
        if not isinstance(deps, dict):
            return refs
        for name, raw in deps.items():
            if not isinstance(name, str):
                continue
            # Poetry entries can be either a bare version string OR a
            # dict with `{version = "..."}` (sometimes with `python`).
            version: str
            if isinstance(raw, str):
                version = raw
            elif isinstance(raw, dict):
                value = raw.get("version")
                if not isinstance(value, str):
                    continue
                version = value
            else:
                continue
            bare = strip_version_specifier(version)
            if not bare or name in seen:
                continue
            seen.add(name)
            refs.append(
                make_library_ref(
                    ecosystem=Ecosystem.PYPI,
                    name=name,
                    version=version,
                    manifest_path=manifest_path,
                )
            )
        return refs


__all__ = ["PyprojectParser"]


assert isinstance(PyprojectParser(), ManifestParserPort), (
    "PyprojectParser must satisfy ManifestParserPort"
)
