"""Diff domain entities.

Pure-Python value objects describing a parsed git diff. No I/O, no framework deps.

These models are the contract the `GitPort` protocol returns and that the
downstream chunker / planner / lens nodes consume. Keeping them Pydantic v2
models lets us validate the parser output and freeze the shapes the rest of
the pipeline depends on.
"""
from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


class ChangeKind(StrEnum):
    """The kind of change git reports for a file."""

    ADDED = "added"
    MODIFIED = "modified"
    DELETED = "deleted"
    RENAMED = "renamed"
    COPIED = "copied"
    BINARY = "binary"


class Hunk(BaseModel):
    """One `@@ ... @@` hunk header plus the ` `, `+`, `-` lines that follow.

    The raw `lines` are kept verbatim (including the leading single-character
    marker) so downstream chunkers can reconstruct the per-file diff text
    without re-running `git diff`.
    """

    header: str = Field(
        description="Raw header line, e.g. '@@ -10,7 +10,9 @@ def foo()'.",
    )
    old_start: int = Field(ge=0, description="First old-side line number (1-indexed).")
    old_lines: int = Field(ge=0, description="Old-side line count; 0 for pure inserts.")
    new_start: int = Field(ge=0, description="First new-side line number (1-indexed).")
    new_lines: int = Field(ge=0, description="New-side line count; 0 for pure deletes.")
    lines: list[str] = Field(
        default_factory=list,
        description="Raw diff lines starting with ' ', '+', or '-'.",
    )


class FileChange(BaseModel):
    """One file changed by the diff.

    Hunks are ordered as git emitted them. Binary files carry
    `is_binary=True` and an empty `hunks` list — the chunker is expected to
    skip them rather than try to parse their content.
    """

    path: str = Field(description="Repo-relative path using forward slashes.")
    old_path: str | None = Field(
        default=None,
        description="Set when kind is RENAMED or COPIED.",
    )
    kind: ChangeKind
    insertions: int = Field(ge=0)
    deletions: int = Field(ge=0)
    is_binary: bool = Field(
        default=False,
        description="True for files git classified as binary (no parseable hunks).",
    )
    hunks: list[Hunk] = Field(default_factory=list)
    language_hint: str | None = Field(
        default=None,
        description="Best-effort language inferred from extension (e.g. 'python').",
    )


class DiffMetadata(BaseModel):
    """Top-level metadata for a diff between two refs."""

    repo: str = Field(description="Absolute path to the repo on disk.")
    base: str = Field(description="Base ref (commit SHA, branch, or tag).")
    head: str = Field(description="Head ref (commit SHA, branch, or tag).")
    total_files: int = Field(default=0, ge=0)
    total_insertions: int = Field(default=0, ge=0)
    total_deletions: int = Field(default=0, ge=0)
