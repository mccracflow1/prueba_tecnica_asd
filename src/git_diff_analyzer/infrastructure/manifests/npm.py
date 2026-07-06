"""npm manifest parser.

Handles:
- `package.json` — reads `dependencies`, `devDependencies`,
  `peerDependencies`, and `optionalDependencies`. The lockfile (`package-lock.json`)
  is also handled by this parser to keep npm dispatching simple.
- `package-lock.json` — reads the resolved versions for v2/v3 lockfiles
  (`packages[].version`) and v1 lockfiles (`dependencies[].version`).

The parser dispatches on the file name only — it does NOT split into two
classes (one per shape). That keeps the registry surface small and lets
the same `npm` ecosystem tag cover both cases.

Version handling:
- `package.json` strings like `"^2.31.0"`, `"~2.31.0"`, `">=2.31.0"`, etc.
  are reduced to the bare version (`"2.31.0"`).
- `package-lock.json` `packages[].version` is already a bare version
  (lockfile invariant), so no stripping is needed.
"""
from __future__ import annotations

import json
from pathlib import Path

from git_diff_analyzer.domain.entities.diff import FileChange
from git_diff_analyzer.domain.entities.library import Ecosystem, LibraryRef
from git_diff_analyzer.domain.ports.manifest_parser import (
    ManifestParserError,
    ManifestParserPort,
)
from git_diff_analyzer.infrastructure.manifests._git import read_file_at
from git_diff_analyzer.infrastructure.manifests._helpers import make_library_ref

# File basenames this parser claims.
_PACKAGE_JSON = "package.json"
_PACKAGE_LOCK = "package-lock.json"

# Sections of `package.json` that may contain version-pinned deps.
_DEPENDENCY_KEYS: tuple[str, ...] = (
    "dependencies",
    "devDependencies",
    "peerDependencies",
    "optionalDependencies",
)


class NpmParser:
    """Parser for `package.json` + `package-lock.json` (npm ecosystem)."""

    ecosystem: Ecosystem = Ecosystem.NPM

    def matches(self, change: FileChange) -> bool:
        """Return True for `package.json` and `package-lock.json` files.

        Args:
            change: The changed file.

        Returns:
            True when the file's basename is `package.json` or
            `package-lock.json`; False otherwise.
        """
        name = Path(change.path).name
        return name in (_PACKAGE_JSON, _PACKAGE_LOCK)

    def parse(
        self,
        *,
        change: FileChange,
        repo: Path,
        base: str,
        head: str,
    ) -> list[LibraryRef]:
        """Parse the manifest at `head` and return `LibraryRef` entries.

        Args:
            change: The `FileChange` describing the manifest.
            repo: Absolute path to the git working tree.
            base: Base ref (unused — npm manifests only need `head`).
            head: Head ref to read the manifest from.

        Returns:
            List of `LibraryRef` entries; one per declared dependency.
            Empty when the manifest has no dependencies.

        Raises:
            ManifestParserError: when the file content is not valid JSON
                or cannot be read from the repo.
        """
        _ = base  # npm: head-only; lockfile may carry version diffs later.
        content = read_file_at(repo, head, change.path)

        try:
            parsed = json.loads(content)
        except json.JSONDecodeError as exc:
            raise ManifestParserError(
                f"npm: invalid JSON in {change.path}: {exc.msg} (line {exc.lineno})"
            ) from exc

        if not isinstance(parsed, dict):
            raise ManifestParserError(
                f"npm: top-level JSON in {change.path} is not an object"
            )

        name = Path(change.path).name
        if name == _PACKAGE_JSON:
            return self._parse_package_json(parsed, change.path)
        return self._parse_package_lock(parsed, change.path)

    @staticmethod
    def _parse_package_json(data: dict[str, object], manifest_path: str) -> list[LibraryRef]:
        """Extract deps from a `package.json` object.

        Args:
            data: Decoded JSON.
            manifest_path: For attribution in the returned refs.

        Returns:
            One `LibraryRef` per dep across `dependencies`,
            `devDependencies`, `peerDependencies`, and `optionalDependencies`.
        """
        refs: list[LibraryRef] = []
        seen: set[str] = set()
        for key in _DEPENDENCY_KEYS:
            section = data.get(key)
            if not isinstance(section, dict):
                continue
            for pkg_name, version in section.items():
                if not isinstance(pkg_name, str) or not isinstance(version, str):
                    continue
                if pkg_name in seen:
                    # Same package pinned in multiple sections → dedupe.
                    continue
                seen.add(pkg_name)
                refs.append(
                    make_library_ref(
                        ecosystem=Ecosystem.NPM,
                        name=pkg_name,
                        version=version,
                        manifest_path=manifest_path,
                    )
                )
        return refs

    @staticmethod
    def _parse_package_lock(data: dict[str, object], manifest_path: str) -> list[LibraryRef]:
        """Extract deps from a v1/v2/v3 `package-lock.json` object.

        Strategy:
        - v3 (`lockfileVersion >= 2`): iterate `packages` map. Each key is
          either `""` (the root) or a `node_modules/<name>` path. We skip
          the root and dedupe by package name.
        - v1 (`lockfileVersion == 1`): iterate the recursive `dependencies`
          tree. We only want one entry per top-level name, so we recurse
          and dedupe by name.

        Args:
            data: Decoded JSON.
            manifest_path: For attribution in the returned refs.

        Returns:
            One `LibraryRef` per resolved package.
        """
        lockfile_version = data.get("lockfileVersion")
        if isinstance(lockfile_version, int) and lockfile_version >= 2:
            return NpmParser._parse_lock_v2(data, manifest_path)
        return NpmParser._parse_lock_v1(data, manifest_path)

    @staticmethod
    def _parse_lock_v2(data: dict[str, object], manifest_path: str) -> list[LibraryRef]:
        """Parse the `packages` map of a v2/v3 lockfile.

        Args:
            data: Decoded JSON.
            manifest_path: For attribution in the returned refs.

        Returns:
            One `LibraryRef` per non-root package.
        """
        refs: list[LibraryRef] = []
        packages = data.get("packages")
        if not isinstance(packages, dict):
            return refs
        seen: set[str] = set()
        for pkg_path, entry in packages.items():
            if not isinstance(pkg_path, str) or not isinstance(entry, dict):
                continue
            if pkg_path == "":
                # Root entry — not a dependency.
                continue
            name = entry.get("name") if isinstance(entry.get("name"), str) else None
            version = entry.get("version") if isinstance(entry.get("version"), str) else None
            if name is None:
                # Derive name from the LAST `node_modules/<name>` segment
                # of the path. Workspaces sometimes omit the explicit
                # `name` field; nested installs use `node_modules/foo/
                # node_modules/bar` and the leaf is the leaf.
                if "node_modules/" in pkg_path:
                    name = pkg_path.rsplit("node_modules/", 1)[-1].rstrip("/")
                else:
                    name = None
            if not name or not version or name in seen:
                continue
            seen.add(name)
            refs.append(
                make_library_ref(
                    ecosystem=Ecosystem.NPM,
                    name=name,
                    version=version,
                    manifest_path=manifest_path,
                )
            )
        return refs

    @staticmethod
    def _parse_lock_v1(data: dict[str, object], manifest_path: str) -> list[LibraryRef]:
        """Parse the recursive `dependencies` tree of a v1 lockfile.

        Args:
            data: Decoded JSON.
            manifest_path: For attribution in the returned refs.

        Returns:
            One `LibraryRef` per package found in the tree (deduped by name).
        """
        refs: list[LibraryRef] = []
        seen: set[str] = set()

        def _walk(section: object) -> None:
            if not isinstance(section, dict):
                return
            for name, entry in section.items():
                if not isinstance(name, str) or not isinstance(entry, dict):
                    continue
                version = entry.get("version") if isinstance(entry.get("version"), str) else None
                if version and name not in seen:
                    seen.add(name)
                    refs.append(
                        make_library_ref(
                            ecosystem=Ecosystem.NPM,
                            name=name,
                            version=version,
                            manifest_path=manifest_path,
                        )
                    )
                nested = entry.get("dependencies")
                if nested is not None:
                    _walk(nested)

        _walk(data.get("dependencies"))
        return refs


__all__ = ["NpmParser"]


# Defensive: ensure the class satisfies the protocol at import time.
# `runtime_checkable` is used so an `isinstance` check is cheap.
assert isinstance(NpmParser(), ManifestParserPort), "NpmParser must satisfy ManifestParserPort"
