"""Cargo manifest parser (`Cargo.toml` + `Cargo.lock`).

Reads:
- `[dependencies]`, `[dev-dependencies]`, `[build-dependencies]` from
  `Cargo.toml`. Each value is a bare version string OR an inline table
  `{ version = "..." }`.
- `Cargo.lock`: iterates `package[]` entries (dedupes by name when
  multiple targets share a version).

Both file shapes are TOML; we use stdlib `tomllib`. No third-party deps.
"""
from __future__ import annotations

import tomllib
from pathlib import Path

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

# Tables Cargo uses for dep sections.
_DEP_TABLES: tuple[str, ...] = (
    "dependencies",
    "dev-dependencies",
    "build-dependencies",
)


class CargoParser:
    """Parser for `Cargo.toml` + `Cargo.lock` (Rust crates.io)."""

    ecosystem: Ecosystem = Ecosystem.CARGO

    def matches(self, change: FileChange) -> bool:
        """Return True for `Cargo.toml` / `Cargo.lock`.

        Args:
            change: The changed file.

        Returns:
            True when the basename is `Cargo.toml` or `Cargo.lock`.
        """
        name = Path(change.path).name
        return name in {"Cargo.toml", "Cargo.lock"}

    def parse(
        self,
        *,
        change: FileChange,
        repo: Path,
        base: str,
        head: str,
    ) -> list[LibraryRef]:
        """Parse the Cargo manifest at `head` and return `LibraryRef` entries.

        Args:
            change: The `FileChange` describing the manifest.
            repo: Absolute path to the git working tree.
            base: Base ref (unused).
            head: Head ref to read the manifest from.

        Returns:
            List of `LibraryRef` entries.

        Raises:
            ManifestParserError: when the TOML is malformed or the file
                cannot be read.
        """
        _ = base
        content = read_file_at(repo, head, change.path)
        try:
            data = tomllib.loads(content)
        except tomllib.TOMLDecodeError as exc:
            raise ManifestParserError(
                f"cargo: invalid TOML in {change.path}: {exc}"
            ) from exc

        name = Path(change.path).name
        if name == "Cargo.toml":
            return self._parse_cargo_toml(data, change.path)
        return self._parse_cargo_lock(data, change.path)

    @staticmethod
    def _parse_cargo_toml(data: dict[str, object], manifest_path: str) -> list[LibraryRef]:
        """Extract deps from `[dependencies]` and friends.

        Args:
            data: Decoded TOML.
            manifest_path: For attribution.

        Returns:
            `LibraryRef` list, deduped by name.
        """
        refs: list[LibraryRef] = []
        seen: set[str] = set()
        for table in _DEP_TABLES:
            section = data.get(table)
            if not isinstance(section, dict):
                continue
            for name, value in section.items():
                if not isinstance(name, str):
                    continue
                version = _cargo_version(value)
                bare = strip_version_specifier(version) if version else ""
                if not bare or name in seen:
                    continue
                seen.add(name)
                refs.append(
                    make_library_ref(
                        ecosystem=Ecosystem.CARGO,
                        name=name,
                        version=version,
                        manifest_path=manifest_path,
                    )
                )
        return refs

    @staticmethod
    def _parse_cargo_lock(data: dict[str, object], manifest_path: str) -> list[LibraryRef]:
        """Extract deps from `[[package]]` entries.

        Workspace members (the project's own crates) carry no `source`
        field — every external dep has one (e.g. `source = "registry+..."`).
        We filter by the presence of `source` so the audit only sees
        third-party crates.

        Args:
            data: Decoded TOML.
            manifest_path: For attribution.

        Returns:
            One `LibraryRef` per unique external package name.
        """
        refs: list[LibraryRef] = []
        packages = data.get("package")
        if not isinstance(packages, list):
            return refs
        seen: set[str] = set()
        for entry in packages:
            if not isinstance(entry, dict):
                continue
            name = entry.get("name")
            version = entry.get("version")
            source = entry.get("source")
            if not isinstance(name, str) or not isinstance(version, str):
                continue
            # Skip workspace members — they have no `source` field.
            if not isinstance(source, str) or not source:
                continue
            if name in seen:
                continue
            seen.add(name)
            refs.append(
                make_library_ref(
                    ecosystem=Ecosystem.CARGO,
                    name=name,
                    version=version,
                    manifest_path=manifest_path,
                )
            )
        return refs


def _cargo_version(value: object) -> str:
    """Extract a version string from a Cargo dep entry.

    Args:
        value: Either a bare version string (`"1.2.3"`) or an inline table
            (`{ version = "1.2.3", features = [...] }`). Path/git deps
            without a `version` key return `""`.

    Returns:
        The raw version string (operator already absent in Cargo
        convention), or `""` when no version is present.
    """
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        v = value.get("version")
        if isinstance(v, str):
            return v
    return ""


__all__ = ["CargoParser"]


assert isinstance(CargoParser(), ManifestParserPort), (
    "CargoParser must satisfy ManifestParserPort"
)
