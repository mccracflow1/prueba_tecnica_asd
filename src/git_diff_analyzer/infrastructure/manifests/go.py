"""Go module parser (`go.mod` + `go.sum`).

`go.mod` is *mostly* line-oriented: the `require ( … )` block and the
single-line `require foo v1.2.3` statements. We split the file on lines
and apply a small state machine to capture the multi-line block.

`go.sum` lines look like `module/path v1.2.3 h1:hash= h1:hash=`. The
version is the token immediately after the module path. Pseudo-versions
(`v0.0.0-20210101120000-abcdef123456`) are kept verbatim.

We use stdlib only.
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
from git_diff_analyzer.infrastructure.manifests._helpers import make_library_ref

# `module/path v1.2.3` — used both for single-line `require` statements and
# `go.sum` entries. Module paths may contain dots, slashes, and uppercase
# letters (e.g. `github.com/Azure/azure-sdk-for-go`). Pseudo-versions are
# `v0.0.0-YYYYMMDDHHMMSS-abcdef…`.
#
# The trailing `(?:\s+.*)?` swallows the rest of the line so `go.sum`
# lines like `github.com/foo v1.2.3 h1:hash= h2:hash=` match (otherwise
# the trailing hashes would prevent the `$` anchor from succeeding).
_MOD_VERSION_RE = re.compile(
    r"^(?P<module>[A-Za-z0-9_.\-/]+)\s+(?P<version>v[A-Za-z0-9.\-+]+)(?:\s+.*)?$"
)


class GoParser:
    """Parser for `go.mod` + `go.sum` (Go module ecosystem)."""

    ecosystem: Ecosystem = Ecosystem.GO

    def matches(self, change: FileChange) -> bool:
        """Return True for `go.mod` / `go.sum`.

        Args:
            change: The changed file.

        Returns:
            True when the basename is `go.mod` or `go.sum`.
        """
        return Path(change.path).name in {"go.mod", "go.sum"}

    def parse(
        self,
        *,
        change: FileChange,
        repo: Path,
        base: str,
        head: str,
    ) -> list[LibraryRef]:
        """Parse the Go module manifest at `head`.

        Args:
            change: The `FileChange` describing the manifest.
            repo: Absolute path to the git working tree.
            base: Base ref (unused).
            head: Head ref to read the manifest from.

        Returns:
            `LibraryRef` list, deduped by module path.

        Raises:
            ManifestParserError: when the file cannot be read.
        """
        _ = base
        content = read_file_at(repo, head, change.path)
        name = Path(change.path).name
        if name == "go.mod":
            return self._parse_go_mod(content, change.path)
        return self._parse_go_sum(content, change.path)

    @staticmethod
    def _parse_go_mod(content: str, manifest_path: str) -> list[LibraryRef]:
        """Extract deps from a `go.mod` file.

        Strategy:
        1. Track whether we're inside a multi-line `require ( … )` block.
        2. Also recognise single-line `require …` statements outside any
           block (these include the indirect marker `// indirect`).
        3. Skip the first module path (the project's own module).
        4. Skip the `go <version>` directive and `toolchain` lines.

        Args:
            content: Raw `go.mod` content.
            manifest_path: For attribution.

        Returns:
            `LibraryRef` list, deduped by module path.
        """
        refs: list[LibraryRef] = []
        seen: set[str] = set()
        project_module: str | None = None
        in_require_block = False

        for raw in content.splitlines():
            line = raw.split("//", 1)[0].strip()
            if not line:
                continue

            if line.startswith("module "):
                project_module = line[len("module "):].strip()
                continue

            if line.startswith("require "):
                # Single-line form: `require foo v1.2.3`.
                token = line[len("require "):].strip().split()
                if len(token) >= 2 and not token[0].startswith("("):
                    module_path = token[0]
                    version = token[1]
                    if _go_emit(refs, seen, project_module, module_path, version, manifest_path):
                        continue
                # Otherwise it opens a block — fall through to block parser.
                in_require_block = True
                continue

            if in_require_block:
                if line == ")" or line == ")":
                    in_require_block = False
                    continue
                token = line.split()
                if len(token) >= 2:
                    module_path = token[0]
                    version = token[1]
                    _go_emit(refs, seen, project_module, module_path, version, manifest_path)

        return refs

    @staticmethod
    def _parse_go_sum(content: str, manifest_path: str) -> list[LibraryRef]:
        """Extract deps from a `go.sum` file.

        Args:
            content: Raw `go.sum` content.
            manifest_path: For attribution.

        Returns:
            `LibraryRef` list, deduped by module path.
        """
        refs: list[LibraryRef] = []
        seen: set[str] = set()
        for raw in content.splitlines():
            line = raw.strip()
            if not line:
                continue
            match = _MOD_VERSION_RE.match(line)
            if match is None:
                continue
            module_path = match.group("module")
            version = match.group("version")
            if module_path in seen:
                continue
            seen.add(module_path)
            refs.append(
                make_library_ref(
                    ecosystem=Ecosystem.GO,
                    name=module_path,
                    version=version,
                    manifest_path=manifest_path,
                )
            )
        return refs


def _go_emit(
    refs: list[LibraryRef],
    seen: set[str],
    project_module: str | None,
    module_path: str,
    version: str,
    manifest_path: str,
) -> bool:
    """Append a Go `LibraryRef` to `refs` if appropriate.

    Args:
        refs: Accumulator list (mutated).
        seen: Set of already-emitted module paths (mutated).
        project_module: The first `module …` declaration, to skip self-references.
        module_path: Module path from the require line.
        version: Module version from the require line.
        manifest_path: For attribution.

    Returns:
        True when the entry was appended (or already-seen), False when
        it should be skipped (self-reference).
    """
    if project_module is not None and module_path == project_module:
        return False
    if module_path in seen:
        return True
    seen.add(module_path)
    refs.append(
        make_library_ref(
            ecosystem=Ecosystem.GO,
            name=module_path,
            version=version,
            manifest_path=manifest_path,
        )
    )
    return True


__all__ = ["GoParser"]


assert isinstance(GoParser(), ManifestParserPort), (
    "GoParser must satisfy ManifestParserPort"
)
