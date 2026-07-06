"""ManifestParser — Protocol for ecosystem-specific dependency parsers.

Each parser owns a set of glob patterns; the `ManifestParserRegistry`
dispatches by matching `FileChange.path` against each parser's
`matches(change) -> bool` predicate.

Parsers MUST live under `infrastructure/manifests/` and use only the Python
standard library (`json`, `tomllib`, `xml.etree.ElementTree`, `pathlib`, `re`,
`subprocess`). They MAY shell out to `git show <ref>:<path>` via the helper
exposed in `infrastructure/manifests._git`, but they MUST NOT import from
`langchain*` or `httpx` (hex boundary).

See `openspec/specs/library-version-audit/spec.md` for the scenario catalogue
each parser must satisfy.
"""
from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable

from git_diff_analyzer.domain.entities.diff import FileChange
from git_diff_analyzer.domain.entities.library import Ecosystem, LibraryRef


class ManifestParserError(RuntimeError):
    """Raised when a manifest cannot be parsed.

    The original exception MUST be chained via `raise … from exc` by the
    adapter so the orchestrator can log a meaningful traceback.
    """


@runtime_checkable
class ManifestParserPort(Protocol):
    """Protocol every ecosystem-specific manifest parser must implement.

    A parser advertises which `Ecosystem` it belongs to via the
    `ecosystem` class attribute (used by the registry to attribute warnings
    back to the right ecosystem).
    """

    ecosystem: Ecosystem

    def matches(self, change: FileChange) -> bool:
        """Return True when this parser handles the changed `change`.

        Args:
            change: The `FileChange` produced by the `GitPort` adapter.

        Returns:
            True when this parser's glob set covers `change.path`,
            False otherwise.
        """
        ...

    def parse(
        self,
        *,
        change: FileChange,
        repo: Path,
        base: str,
        head: str,
    ) -> list[LibraryRef]:
        """Extract `LibraryRef` entries from the manifest at the diff'd version.

        Implementations MUST fetch the file content from `repo` at `head`
        (and optionally `base` for version comparison) via stdlib or
        `subprocess` (`git show <head>:<path>`). They MUST NOT import from
        `langchain*` or `httpx` (hex boundary — domain layer is pure-Python).

        Args:
            change: The `FileChange` to parse.
            repo: Absolute path to the git working tree.
            base: Base ref (commit SHA, branch, or tag).
            head: Head ref (commit SHA, branch, or tag).

        Returns:
            A list of `LibraryRef` entries parsed from the manifest at the
            `head` ref. Empty when the manifest is empty or the parser
            could not extract any libraries.

        Raises:
            ManifestParserError: when the manifest content is malformed
                or cannot be decoded. Callers (the registry / the library
                audit node) catch this and surface a single INFO finding
                rather than aborting the whole audit.
        """
        ...


class ManifestParserRegistry:
    """Holds parsers and dispatches by path match.

    Iteration order matches constructor insertion order so registries built
    with the canonical `default_registry()` always dispatch deterministically
    (important for snapshot tests).
    """

    def __init__(self, parsers: list[ManifestParserPort]) -> None:
        """Initialize with the ordered list of parsers.

        Args:
            parsers: Concrete parsers (any object implementing the
                `ManifestParserPort` protocol).
        """
        self._parsers: list[ManifestParserPort] = list(parsers)

    def for_change(self, change: FileChange) -> ManifestParserPort | None:
        """Return the first parser that handles `change`, or `None`.

        Args:
            change: The `FileChange` to dispatch on.

        Returns:
            The first matching parser in insertion order, or `None` when
            no parser claims the file (i.e. unsupported ecosystem).
        """
        for parser in self._parsers:
            if parser.matches(change):
                return parser
        return None

    @property
    def parsers(self) -> tuple[ManifestParserPort, ...]:
        """Return the parsers as an immutable tuple (insertion order)."""
        return tuple(self._parsers)


__all__ = [
    "ManifestParserError",
    "ManifestParserPort",
    "ManifestParserRegistry",
]
