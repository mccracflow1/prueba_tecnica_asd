"""NuGet manifest parser (`*.csproj` + `packages.lock.json`).

`*.csproj` is XML — `<PackageReference Include="X" Version="Y" />`.
We accept any file ending in `.csproj` because solution layouts often
ship multiple projects.

`packages.lock.json` is JSON — `{ "dependencies": { "<id>/<version>": { "resolved": "..." } } }`.
"""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from git_diff_analyzer.domain.entities.diff import FileChange
from git_diff_analyzer.domain.entities.library import Ecosystem, LibraryRef
from git_diff_analyzer.domain.ports.manifest_parser import (
    ManifestParserError,
    ManifestParserPort,
)
from git_diff_analyzer.infrastructure.manifests._git import read_file_at
from git_diff_analyzer.infrastructure.manifests._helpers import make_library_ref

_CSPROJ_RE = re.compile(r"\.csproj$", re.IGNORECASE)


class NuGetParser:
    """Parser for `*.csproj` + `packages.lock.json` (NuGet ecosystem)."""

    ecosystem: Ecosystem = Ecosystem.NUGET

    def matches(self, change: FileChange) -> bool:
        """Return True for `.csproj` files and `packages.lock.json`.

        Args:
            change: The changed file.

        Returns:
            True when the basename matches `.csproj` or equals
            `packages.lock.json`.
        """
        name = Path(change.path).name
        if bool(_CSPROJ_RE.search(name)):
            return True
        return name == "packages.lock.json"

    def parse(
        self,
        *,
        change: FileChange,
        repo: Path,
        base: str,
        head: str,
    ) -> list[LibraryRef]:
        """Parse the NuGet manifest at `head`.

        Args:
            change: The `FileChange` describing the manifest.
            repo: Absolute path to the git working tree.
            base: Base ref (unused).
            head: Head ref to read the manifest from.

        Returns:
            `LibraryRef` list, deduped by package id.

        Raises:
            ManifestParserError: when the file cannot be read or the
                XML/JSON is malformed.
        """
        _ = base
        content = read_file_at(repo, head, change.path)
        name = Path(change.path).name
        if name == "packages.lock.json":
            return self._parse_lockfile(content, change.path)
        return self._parse_csproj(content, change.path)

    @staticmethod
    def _parse_csproj(content: str, manifest_path: str) -> list[LibraryRef]:
        """Extract `<PackageReference>` entries from a `.csproj` file.

        Args:
            content: Raw XML.
            manifest_path: For attribution.

        Returns:
            `LibraryRef` list, deduped by package id.
        """
        refs: list[LibraryRef] = []
        seen: set[str] = set()
        try:
            root = ET.fromstring(content)
        except ET.ParseError as exc:
            raise ManifestParserError(
                f"nuget: invalid XML in {manifest_path}: {exc}"
            ) from exc

        for element in root.iter():
            tag = element.tag
            # Match both namespaced and bare `<PackageReference>`.
            local = tag.split("}", 1)[-1] if "}" in tag else tag
            if local != "PackageReference":
                continue
            name = element.get("Include") or element.get("Update")
            version = element.get("Version")
            if not name or not version:
                continue
            if name in seen:
                continue
            seen.add(name)
            refs.append(
                make_library_ref(
                    ecosystem=Ecosystem.NUGET,
                    name=name,
                    version=version,
                    manifest_path=manifest_path,
                )
            )
        return refs

    @staticmethod
    def _parse_lockfile(content: str, manifest_path: str) -> list[LibraryRef]:
        """Extract entries from `packages.lock.json`.

        Args:
            content: Raw JSON.
            manifest_path: For attribution.

        Returns:
            `LibraryRef` list, deduped by package id.
        """
        refs: list[LibraryRef] = []
        seen: set[str] = set()
        try:
            data = json.loads(content)
        except json.JSONDecodeError as exc:
            raise ManifestParserError(
                f"nuget: invalid JSON in {manifest_path}: {exc.msg} (line {exc.lineno})"
            ) from exc

        deps = data.get("dependencies") if isinstance(data, dict) else None
        if not isinstance(deps, dict):
            return refs
        for key in deps:
            # Key is `<id>/<version>`.
            if not isinstance(key, str) or "/" not in key:
                continue
            name, version = key.split("/", 1)
            if not name or not version or name in seen:
                continue
            seen.add(name)
            refs.append(
                make_library_ref(
                    ecosystem=Ecosystem.NUGET,
                    name=name,
                    version=version,
                    manifest_path=manifest_path,
                )
            )
        return refs


__all__ = ["NuGetParser"]


assert isinstance(NuGetParser(), ManifestParserPort), (
    "NuGetParser must satisfy ManifestParserPort"
)
