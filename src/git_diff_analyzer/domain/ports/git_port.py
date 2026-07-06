"""Git port — protocol for any git diff source.

Hex boundary: this module MUST NOT import from `infrastructure/`. Adapters
implementing `GitPort` live under `infrastructure/git/`.

The protocol surface is intentionally minimal: one `get_diff` call that
returns both the diff-level metadata and the per-file changes. Implementers
MUST raise `GitPortError` (not a generic exception) on any failure mode so
the orchestrator can present a clean error to the caller.
"""
from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable

from git_diff_analyzer.domain.entities.diff import DiffMetadata, FileChange


class GitPortError(RuntimeError):
    """Raised when a `GitPort` cannot produce a diff.

    The original git stderr (if any) is preserved in the message and the
    original exception is chained via `raise … from exc` by the adapter.
    """


@runtime_checkable
class GitPort(Protocol):
    """Protocol every git diff source must implement.

    A `GitPort` returns a fully-parsed `tuple[DiffMetadata, list[FileChange]]`.
    Implementations MUST reject binary files by setting `FileChange.is_binary`
    to `True` (with empty hunks) instead of trying to parse them.
    """

    def get_diff(
        self,
        *,
        repo: Path,
        base: str,
        head: str,
    ) -> tuple[DiffMetadata, list[FileChange]]:
        """Return the parsed diff between `base` and `head` for `repo`.

        Args:
            repo: Absolute path to the repo on disk (must be a git worktree).
            base: Base ref — commit SHA, branch, or tag.
            head: Head ref — commit SHA, branch, or tag.

        Returns:
            A `(DiffMetadata, list[FileChange])` pair. `FileChange` entries
            are ordered by `path` for deterministic downstream chunking.

        Raises:
            GitPortError: on missing repo, missing refs, or git CLI failure.
        """
        ...
