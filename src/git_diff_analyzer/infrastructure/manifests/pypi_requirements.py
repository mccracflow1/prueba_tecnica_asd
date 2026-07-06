"""`requirements.txt`-style parser (PEP 508 via stdlib `re`).

We avoid `packaging.requirements.Requirement` to keep the parser stdlib-only
per the hard rule ("Manifest parsers MUST use stdlib only"). The subset we
need is tiny:

    name==1.2.3
    name>=1.2.3
    name~=1.2.3
    name>=1.0,<2.0        # first operator wins

Comments (`# …`), blank lines, `-r other.txt`, `-e .`, `-c constraints.txt`,
git+ URLs, hashes (`--hash=sha256:…`) are skipped. The parser only handles
simple, audit-worthy pinned deps.

Marker expressions (`; python_version < "3.10"`) are stripped.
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

# Per-line: capture `name`, then a (possibly empty) version spec.
# Operators accepted: == === != <= >= ~= < >. The first operator
# terminates the name; everything after is the version spec.
_REQ_LINE_RE = re.compile(
    r"""
    ^\s*
    (?P<name>[A-Za-z0-9][A-Za-z0-9_.\-]*)   # PEP 503 normalized name
    \s*
    (?P<spec>
        (?:==|===|!=|>=|<=|~=|>|<)        # one operator
        \s*
        [^;\s#]+                          # version + any extras
    )?
    \s*
    (?:;[^#\n]*)?                        # optional PEP 508 marker (stripped)
    \s*$
    """,
    re.VERBOSE,
)

# Filenames this parser claims. `requirements-dev.txt` is a common variant
# (used by many open-source projects including this one).
_REQUIREMENTS_FILES: frozenset[str] = frozenset(
    {"requirements.txt", "requirements-dev.txt"}
)


class RequirementsParser:
    """Parser for `requirements.txt` / `requirements-dev.txt`."""

    ecosystem: Ecosystem = Ecosystem.PYPI

    def matches(self, change: FileChange) -> bool:
        """Return True for any `requirements*.txt` file.

        Args:
            change: The changed file.

        Returns:
            True when the basename matches `requirements*.txt`.
        """
        name = Path(change.path).name
        if name in _REQUIREMENTS_FILES:
            return True
        # Also accept `requirements-foo.txt` style custom suffixes.
        return name.startswith("requirements-") and name.endswith(".txt")

    def parse(
        self,
        *,
        change: FileChange,
        repo: Path,
        base: str,
        head: str,
    ) -> list[LibraryRef]:
        """Parse `requirements*.txt` and return `LibraryRef` entries.

        Args:
            change: The `FileChange` describing the manifest.
            repo: Absolute path to the git working tree.
            base: Base ref (unused).
            head: Head ref to read the manifest from.

        Returns:
            List of `LibraryRef` entries for pinned deps; one per
            non-skipped, parseable line.

        Raises:
            ManifestParserError: when the file cannot be read.
        """
        _ = base
        content = read_file_at(repo, head, change.path)
        return self._parse_lines(content.splitlines(), change.path)

    @staticmethod
    def _parse_lines(lines: list[str], manifest_path: str) -> list[LibraryRef]:
        """Parse a list of requirement lines.

        Args:
            lines: Lines from `requirements.txt` (no `\\n`).
            manifest_path: For attribution in returned refs.

        Returns:
            List of `LibraryRef` entries, in input order. Comment,
            reference, editable, constraint, URL, and hash-only lines
            are silently skipped.
        """
        refs: list[LibraryRef] = []
        seen: set[str] = set()
        for raw in lines:
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            # Skip option flags we don't model.
            if line.startswith(("-r ", "-c ", "-e ", "--", "-i ", "-f ", "--hash")):
                continue
            # Skip VCS / URL / path deps (no audit-worthy version).
            if "://" in line or line.startswith("./") or line.startswith("/"):
                continue

            match = _REQ_LINE_RE.match(line)
            if match is None:
                continue
            name = match.group("name")
            spec = match.group("spec") or ""
            bare_version = strip_version_specifier(spec) if spec else ""
            if not bare_version or name in seen:
                continue
            seen.add(name)
            refs.append(
                make_library_ref(
                    ecosystem=Ecosystem.PYPI,
                    name=name,
                    version=spec or bare_version,
                    manifest_path=manifest_path,
                )
            )
        return refs


__all__ = ["RequirementsParser"]


assert isinstance(RequirementsParser(), ManifestParserPort), (
    "RequirementsParser must satisfy ManifestParserPort"
)
