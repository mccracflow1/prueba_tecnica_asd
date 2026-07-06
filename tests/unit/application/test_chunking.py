"""Tests for the two-tier diff chunker.

Covers the four primary scenarios from the PR-2 task list:
- Small file (≤ 4 000 tokens) → 1 chunk with `hunk=None`.
- Large file (> 4 000 tokens) → multiple chunks, each tied to a hunk.
- Empty hunks → 1 empty chunk.
- Binary file → 1 chunk with empty text and `estimated_tokens=0`.
"""
from __future__ import annotations

from git_diff_analyzer.application.chunking import (
    DEFAULT_TIER_THRESHOLD,
    DiffChunk,
    chunk_diff,
    chunk_file_change,
    estimate_tokens,
)
from git_diff_analyzer.domain.entities.diff import ChangeKind, FileChange, Hunk


def _make_change(
    *,
    path: str = "src/example.py",
    hunks: list[Hunk] | None = None,
    is_binary: bool = False,
) -> FileChange:
    """Helper to build a `FileChange` with sane defaults."""
    return FileChange(
        path=path,
        kind=ChangeKind.MODIFIED,
        insertions=10,
        deletions=5,
        is_binary=is_binary,
        hunks=hunks or [],
        language_hint="python",
    )


def _make_hunk(start: int, body_lines: list[str]) -> Hunk:
    """Helper to build a `Hunk` with a given body and 1-based new-side line."""
    header = f"@@ -1 +{start},{len(body_lines)} @@"
    return Hunk(
        header=header,
        old_start=start,
        old_lines=len(body_lines),
        new_start=start,
        new_lines=len(body_lines),
        lines=body_lines,
    )


class TestEstimateTokens:
    """`estimate_tokens` is a simple chars-to-tokens heuristic."""

    def test_empty_string(self) -> None:
        assert estimate_tokens("") == 0

    def test_short_string(self) -> None:
        # 4 chars → 1 token.
        assert estimate_tokens("abcd") == 1

    def test_long_string(self) -> None:
        assert estimate_tokens("a" * 4000) == 1000

    def test_negative_never_returned(self) -> None:
        assert estimate_tokens("") >= 0


class TestBinaryFile:
    """Binary files short-circuit to one empty chunk."""

    def test_binary_emits_single_empty_chunk(self) -> None:
        change = _make_change(path="assets/logo.png", is_binary=True)
        chunks = chunk_file_change(change)
        assert len(chunks) == 1
        assert chunks[0].text == ""
        assert chunks[0].estimated_tokens == 0
        assert chunks[0].hunk is None
        assert chunks[0].file_change is change


class TestEmptyHunks:
    """A `FileChange` with no hunks emits a single empty chunk."""

    def test_empty_hunks_single_chunk(self) -> None:
        change = _make_change(hunks=[])
        chunks = chunk_file_change(change)
        assert len(chunks) == 1
        assert chunks[0].text == ""
        assert chunks[0].estimated_tokens == 0
        assert chunks[0].hunk is None


class TestTier1WholeFile:
    """Files whose reconstructed diff fits in `tier_threshold` are 1 chunk."""

    def test_small_file_single_chunk(self) -> None:
        # 1 hunk, 3 lines ≈ 12 chars + header → well under 4000 tokens.
        hunk = _make_hunk(1, [" x", "+y", "-z"])
        change = _make_change(hunks=[hunk])
        chunks = chunk_file_change(change)
        assert len(chunks) == 1
        assert chunks[0].hunk is None
        assert chunks[0].estimated_tokens <= DEFAULT_TIER_THRESHOLD
        assert chunks[0].estimated_tokens == estimate_tokens(chunks[0].text)
        assert "@@" in chunks[0].text

    def test_small_file_preserves_hunks_in_text(self) -> None:
        h1 = _make_hunk(1, [" line1", "+line2", "-line3"])
        h2 = _make_hunk(10, [" line10", "+line11", " line12"])
        change = _make_change(hunks=[h1, h2])
        chunks = chunk_file_change(change)
        assert len(chunks) == 1
        text = chunks[0].text
        assert h1.header in text
        assert h2.header in text


class TestTier2PerHunk:
    """Files that exceed the token threshold are split per hunk with context."""

    def test_large_file_multiple_chunks(self) -> None:
        # Build hunks whose body alone exceeds the threshold.
        big_line = "x" * 5000  # > 4000 tokens by itself.
        h1 = _make_hunk(1, [f" {big_line}", f"+{big_line}", f" {big_line}"])
        h2 = _make_hunk(100, [f" {big_line}", f"+{big_line}", f" {big_line}"])
        h3 = _make_hunk(200, [f" {big_line}", f"+{big_line}", f" {big_line}"])
        change = _make_change(hunks=[h1, h2, h3])

        chunks = chunk_file_change(change, tier_threshold=4000)
        assert len(chunks) >= 2
        for chunk in chunks:
            assert chunk.hunk is not None
            assert chunk.estimated_tokens > 0

    def test_large_file_chunks_reference_hunks(self) -> None:
        big_line = "x" * 5000
        h1 = _make_hunk(1, [f" {big_line}", f"+{big_line}", f" {big_line}"])
        h2 = _make_hunk(100, [f" {big_line}", f"+{big_line}", f" {big_line}"])
        change = _make_change(hunks=[h1, h2])

        chunks = chunk_file_change(change, tier_threshold=4000)
        seen_hunk_ids = {id(chunk.hunk) for chunk in chunks}
        assert id(h1) in seen_hunk_ids or id(h2) in seen_hunk_ids

    def test_context_lines_carried_across_chunks(self) -> None:
        # Build a scenario where the first hunk alone exceeds the threshold
        # (forces a flush) and the second hunk is small (no second flush).
        # The last 3 lines of the first chunk should appear at the head of
        # the second chunk as context.
        big_line = "X" * 5000  # each line ~1250 tokens
        h1_lines = [
            f" {big_line}",  # ~1251 tokens
            f"+{big_line}",  # ~1251 tokens
            f" {big_line}",  # ~1251 tokens
            f" {big_line}",  # ~1251 tokens
            f" {big_line}",  # ~1251 tokens — total ~6255 tokens > 4000
        ]
        h1 = _make_hunk(1, h1_lines)
        h2 = _make_hunk(10, [" line_a", "+line_b", " line_c"])
        change = _make_change(hunks=[h1, h2])

        chunks = chunk_file_change(change, tier_threshold=4000)
        assert len(chunks) == 2
        # The second chunk should begin with the trailing 3 lines of the
        # first chunk (the last 3 entries of `h1_lines`), followed by h2's
        # header.
        second_lines = chunks[1].text.splitlines()
        h2_header_idx = next(
            (i for i, line in enumerate(second_lines) if h2.header in line),
            None,
        )
        assert h2_header_idx is not None
        assert h2_header_idx <= 3
        # The 3 lines immediately preceding h2's header must be the last 3
        # lines of the first chunk (i.e. the last 3 entries of `h1_lines`).
        context = second_lines[max(0, h2_header_idx - 3):h2_header_idx]
        assert context == h1_lines[-3:]


class TestChunkDiff:
    """`chunk_diff` aggregates over multiple `FileChange` objects."""

    def test_chunks_concatenate_in_order(self) -> None:
        h = _make_hunk(1, [" x", "+y"])
        c1 = _make_change(path="a.py", hunks=[h])
        c2 = _make_change(path="b.py", hunks=[h])
        chunks = chunk_diff([c1, c2])
        assert len(chunks) == 2
        assert chunks[0].file_change is c1
        assert chunks[1].file_change is c2

    def test_empty_changes_produces_empty_list_of_chunks(self) -> None:
        # chunk_diff on an empty input is empty (no FileChange at all).
        assert chunk_diff([]) == []


class TestReturnType:
    """`DiffChunk` is frozen — assigned fields cannot be mutated."""

    def test_diff_chunk_is_frozen(self) -> None:
        change = _make_change(hunks=[])
        chunk = DiffChunk(file_change=change, hunk=None, text="", estimated_tokens=0)
        try:
            chunk.text = "mutated"  # type: ignore[misc]
        except Exception:
            return
        raise AssertionError("DiffChunk should be frozen")
