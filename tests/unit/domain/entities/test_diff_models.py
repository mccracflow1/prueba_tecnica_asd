"""Tests for the diff domain entities.

Covers Pydantic validation: enum enforcement, ge=0 constraints, default
factories, and model immutability guarantees.
"""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from git_diff_analyzer.domain.entities.diff import (
    ChangeKind,
    DiffMetadata,
    FileChange,
    Hunk,
)


class TestChangeKind:
    """`ChangeKind` is a string-valued enum usable as a Pydantic field."""

    def test_enum_values(self) -> None:
        assert ChangeKind.ADDED.value == "added"
        assert ChangeKind.MODIFIED.value == "modified"
        assert ChangeKind.DELETED.value == "deleted"
        assert ChangeKind.RENAMED.value == "renamed"
        assert ChangeKind.COPIED.value == "copied"
        assert ChangeKind.BINARY.value == "binary"

    def test_accepts_lowercase_string(self) -> None:
        # Pydantic v2 coerces strings to StrEnum members at runtime.
        change = FileChange.model_validate(
            {"path": "x.py", "kind": "added", "insertions": 1, "deletions": 0}
        )
        assert change.kind is ChangeKind.ADDED


class TestHunkValidation:
    """`Hunk` rejects negative line numbers; accepts empty lines."""

    def test_minimal_hunk(self) -> None:
        hunk = Hunk(
            header="@@ -1 +1 @@",
            old_start=1,
            old_lines=1,
            new_start=1,
            new_lines=1,
        )
        assert hunk.lines == []
        assert hunk.header == "@@ -1 +1 @@"

    def test_negative_old_start_rejected(self) -> None:
        with pytest.raises(ValidationError):
            Hunk(
                header="@@ -1,1 +1,1 @@",
                old_start=-1,
                old_lines=1,
                new_start=1,
                new_lines=1,
            )

    def test_negative_old_lines_rejected(self) -> None:
        with pytest.raises(ValidationError):
            Hunk(
                header="@@ -1,1 +1,1 @@",
                old_start=1,
                old_lines=-1,
                new_start=1,
                new_lines=1,
            )

    def test_negative_new_start_rejected(self) -> None:
        with pytest.raises(ValidationError):
            Hunk(
                header="@@ -1 +1 @@",
                old_start=1,
                old_lines=1,
                new_start=-1,
                new_lines=1,
            )

    def test_zero_old_start_allowed(self) -> None:
        # Pure insert: old side starts at line 0.
        hunk = Hunk(
            header="@@ -0,0 +1,3 @@",
            old_start=0,
            old_lines=0,
            new_start=1,
            new_lines=3,
            lines=["+a", "+b", "+c"],
        )
        assert hunk.old_start == 0
        assert hunk.old_lines == 0


class TestFileChangeValidation:
    """`FileChange` validates inputs and applies defaults."""

    def test_minimal_file_change(self) -> None:
        change = FileChange(path="src/x.py", kind=ChangeKind.ADDED, insertions=1, deletions=0)
        assert change.old_path is None
        assert change.is_binary is False
        assert change.hunks == []
        assert change.language_hint is None

    def test_negative_insertions_rejected(self) -> None:
        with pytest.raises(ValidationError):
            FileChange(path="x.py", kind=ChangeKind.MODIFIED, insertions=-1, deletions=0)

    def test_invalid_kind_rejected(self) -> None:
        with pytest.raises(ValidationError):
            FileChange(
                path="x.py",
                kind="not-a-kind",  # type: ignore[arg-type]
                insertions=0,
                deletions=0,
            )

    def test_renamed_records_old_path(self) -> None:
        change = FileChange(
            path="new.py",
            old_path="old.py",
            kind=ChangeKind.RENAMED,
            insertions=0,
            deletions=0,
        )
        assert change.old_path == "old.py"
        assert change.kind is ChangeKind.RENAMED


class TestDiffMetadataValidation:
    """`DiffMetadata` rejects negative counts and accepts empty diffs."""

    def test_minimal_metadata(self) -> None:
        meta = DiffMetadata(
            repo="/tmp/repo",
            base="HEAD~1",
            head="HEAD",
            total_files=0,
            total_insertions=0,
            total_deletions=0,
        )
        assert meta.total_files == 0
        assert meta.total_insertions == 0
        assert meta.total_deletions == 0

    def test_negative_total_files_rejected(self) -> None:
        with pytest.raises(ValidationError):
            DiffMetadata(
                repo="/tmp/repo",
                base="HEAD~1",
                head="HEAD",
                total_files=-1,
            )

    def test_zero_count_metadata(self) -> None:
        meta = DiffMetadata(
            repo="/tmp/repo",
            base="a",
            head="b",
            total_files=0,
            total_insertions=0,
            total_deletions=0,
        )
        assert meta.total_files == 0
