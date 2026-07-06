"""Ruby gemfile parser (`Gemfile` + `Gemfile.lock`).

`Gemfile`:
- Lines like `gem "name", "~> 1.2"`, `gem "name", ">= 1.2, < 2.0"`.
- We split the args by comma, take the first as the name, and pick the
  first string token that *contains* a digit as the version spec.

`Gemfile.lock`:
- Lines like `name (version)`. The version is optional (path/git gems
  carry no version).
"""
from __future__ import annotations

import re
from pathlib import Path

from git_diff_analyzer.domain.entities.diff import FileChange
from git_diff_analyzer.domain.entities.library import Ecosystem, LibraryRef
from git_diff_analyzer.domain.ports.manifest_parser import (
    ManifestParserPort,
)
from git_diff_analyzer.infrastructure.manifests._git import read_file_at
from git_diff_analyzer.infrastructure.manifests._helpers import (
    make_library_ref,
    strip_version_specifier,
)

# `gem "name", "1.2.3"` — captures the name (first quoted string) and
# scans the rest of the args for any other quoted string. We don't try
# to be exhaustive about every RubyGems DSL; we accept the canonical form.
_GEM_LINE_RE = re.compile(
    r"""
    ^\s*gem\s+
    ['"](?P<name>[^'"]+)['"]            # gem name
    (?:\s*,\s*(?P<rest>.+?))?           # optional spec args
    \s*$
    """,
    re.VERBOSE,
)

# `name (version)` — captures an optional version inside parens.
_LOCK_LINE_RE = re.compile(r"^\s{4}(?P<name>[A-Za-z0-9_.\-]+)\s*\((?P<version>[^)]+)\)\s*$")


class RubyParser:
    """Parser for `Gemfile` + `Gemfile.lock` (RubyGems ecosystem)."""

    ecosystem: Ecosystem = Ecosystem.RUBYGEMS

    def matches(self, change: FileChange) -> bool:
        """Return True for `Gemfile` / `Gemfile.lock`.

        Args:
            change: The changed file.

        Returns:
            True when the basename matches.
        """
        return Path(change.path).name in {"Gemfile", "Gemfile.lock"}

    def parse(
        self,
        *,
        change: FileChange,
        repo: Path,
        base: str,
        head: str,
    ) -> list[LibraryRef]:
        """Parse the Gemfile / Gemfile.lock at `head`.

        Args:
            change: The `FileChange` describing the manifest.
            repo: Absolute path to the git working tree.
            base: Base ref (unused).
            head: Head ref to read the manifest from.

        Returns:
            `LibraryRef` list, deduped by gem name.

        Raises:
            ManifestParserError: when the file cannot be read.
        """
        _ = base
        content = read_file_at(repo, head, change.path)
        name = Path(change.path).name
        if name == "Gemfile":
            return self._parse_gemfile(content, change.path)
        return self._parse_lockfile(content, change.path)

    @staticmethod
    def _parse_gemfile(content: str, manifest_path: str) -> list[LibraryRef]:
        """Extract gems from a `Gemfile`.

        Args:
            content: Raw Gemfile content.
            manifest_path: For attribution.

        Returns:
            `LibraryRef` list. Lines without an inline version are
            skipped (we can't audit a version we don't know).
        """
        refs: list[LibraryRef] = []
        seen: set[str] = set()
        for raw in content.splitlines():
            line = raw.split("#", 1)[0]
            match = _GEM_LINE_RE.match(line)
            if match is None:
                continue
            name = match.group("name")
            rest = match.group("rest") or ""
            # Pick the first quoted string in `rest` as the version spec.
            version_match = re.search(r"['\"]([^'\"]+)['\"]", rest)
            if version_match is None:
                continue
            spec = version_match.group(1)
            bare = strip_version_specifier(spec)
            if not bare or name in seen:
                continue
            seen.add(name)
            refs.append(
                make_library_ref(
                    ecosystem=Ecosystem.RUBYGEMS,
                    name=name,
                    version=spec,
                    manifest_path=manifest_path,
                )
            )
        return refs

    @staticmethod
    def _parse_lockfile(content: str, manifest_path: str) -> list[LibraryRef]:
        """Extract gems from a `Gemfile.lock`.

        Args:
            content: Raw lockfile content.
            manifest_path: For attribution.

        Returns:
            `LibraryRef` list, deduped by gem name.
        """
        refs: list[LibraryRef] = []
        seen: set[str] = set()
        for raw in content.splitlines():
            match = _LOCK_LINE_RE.match(raw)
            if match is None:
                continue
            name = match.group("name")
            version = match.group("version").strip()
            if not version or name in seen:
                continue
            seen.add(name)
            refs.append(
                make_library_ref(
                    ecosystem=Ecosystem.RUBYGEMS,
                    name=name,
                    version=version,
                    manifest_path=manifest_path,
                )
            )
        return refs


__all__ = ["RubyParser"]


assert isinstance(RubyParser(), ManifestParserPort), (
    "RubyParser must satisfy ManifestParserPort"
)
