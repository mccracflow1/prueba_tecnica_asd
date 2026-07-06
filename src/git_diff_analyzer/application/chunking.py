"""Two-tier diff chunking for the lens fan-out.

Tier 1: whole file (≤ `tier_threshold` tokens).
Tier 2: per-hunk (file > `tier_threshold` tokens; preserve `@@ … @@`
boundaries and carry ± 3 lines of context across hunk splits).

The token estimator is a chars-to-tokens heuristic (`len(text) // 4`) which
is good enough for the planner's purposes — we are not optimising cost
yet, just preventing a 10 000-line diff from blowing the lens context.

The chunker itself is **manifest-agnostic**: it slices any `FileChange`
based on its hunks. The planner decides whether to bypass chunking for
known manifest paths (deferred to PR-4).
"""
from __future__ import annotations

from dataclasses import dataclass

from git_diff_analyzer.domain.entities.diff import FileChange, Hunk

# Default tier threshold in tokens. Exposed via the function parameter so
# the planner (PR-4) can override it without touching this module.
DEFAULT_TIER_THRESHOLD = 4000

# Number of trailing lines carried across chunk flushes to keep continuity.
CONTEXT_LINES = 3


@dataclass(frozen=True)
class DiffChunk:
    """One chunk of a parsed diff, ready to feed to a lens node.

    Attributes:
        file_change: The originating `FileChange`. Carried whole so the
            lens can read `path`, `language_hint`, etc. without a lookup.
        hunk: The hunk this chunk is tied to. `None` for tier-1 chunks
            (whole-file) and for binary skips.
        text: The chunk payload — hunk header + ` `, `+`, `-` lines, with
            ± 3 lines of context carried across flushes. Empty for
            binary skips.
        estimated_tokens: Token estimate (`len(text) // 4`).
    """

    file_change: FileChange
    hunk: Hunk | None
    text: str
    estimated_tokens: int


def estimate_tokens(text: str) -> int:
    """Estimate the number of LLM tokens in `text`.

    Uses a conservative `len(text) // 4` chars-to-tokens heuristic. This
    over-estimates real tokens (modern tokenizers get closer to 3.5
    chars/token) but keeps the planner's budget math simple and safe.

    Args:
        text: Input text.

    Returns:
        Estimated token count. Always `>= 0`.
    """
    return max(0, len(text) // 4)


def _reconstruct_text(hunks: list[Hunk]) -> str:
    """Rebuild the per-file diff text from parsed hunks.

    Args:
        hunks: Ordered hunks as parsed by `SubprocessGitPort`.

    Returns:
        Diff text suitable for chunking. Lines are joined by `\n`; no
        trailing newline is added.
    """
    blocks: list[str] = []
    for hunk in hunks:
        blocks.append(hunk.header)
        blocks.extend(hunk.lines)
    return "\n".join(blocks)


def chunk_file_change(
    change: FileChange,
    *,
    tier_threshold: int = DEFAULT_TIER_THRESHOLD,
) -> list[DiffChunk]:
    """Split one `FileChange` into tier-1 / tier-2 chunks.

    Binary files are emitted as a single empty-text chunk with
    `estimated_tokens=0` so the planner can skip them downstream.

    Args:
        change: The `FileChange` to chunk.
        tier_threshold: Token cap that distinguishes tier-1 (whole file)
            from tier-2 (per-hunk with context).

    Returns:
        Ordered list of `DiffChunk` objects. Empty only when `change`
        carries no hunks and is not marked binary — in that degenerate
        case one empty-text chunk is still returned.
    """
    if change.is_binary:
        return [
            DiffChunk(
                file_change=change,
                hunk=None,
                text="",
                estimated_tokens=0,
            )
        ]

    if not change.hunks:
        return [
            DiffChunk(
                file_change=change,
                hunk=None,
                text="",
                estimated_tokens=0,
            )
        ]

    full_text = _reconstruct_text(change.hunks)
    if estimate_tokens(full_text) <= tier_threshold:
        return [
            DiffChunk(
                file_change=change,
                hunk=None,
                text=full_text,
                estimated_tokens=estimate_tokens(full_text),
            )
        ]

    # Tier 2 — per-hunk with ± 3 lines of context carried across flushes.
    chunks: list[DiffChunk] = []
    buffer: list[str] = []
    context_lines: list[str] = []
    current_hunk: Hunk | None = None

    for hunk in change.hunks:
        if context_lines:
            buffer.extend(context_lines)
            context_lines = []
        buffer.append(hunk.header)
        buffer.extend(hunk.lines)
        current_hunk = hunk

        running_text = "\n".join(buffer)
        if estimate_tokens(running_text) > tier_threshold:
            chunks.append(
                DiffChunk(
                    file_change=change,
                    hunk=current_hunk,
                    text=running_text,
                    estimated_tokens=estimate_tokens(running_text),
                )
            )
            context_lines = list(buffer[-CONTEXT_LINES:]) if buffer else []
            buffer = []

    if buffer:
        tail_text = "\n".join(buffer)
        chunks.append(
            DiffChunk(
                file_change=change,
                hunk=current_hunk,
                text=tail_text,
                estimated_tokens=estimate_tokens(tail_text),
            )
        )

    return chunks


def chunk_diff(
    changes: list[FileChange],
    *,
    tier_threshold: int = DEFAULT_TIER_THRESHOLD,
) -> list[DiffChunk]:
    """Chunk every `FileChange` in `changes`, preserving order.

    Args:
        changes: Ordered list of `FileChange` objects.
        tier_threshold: Token cap; forwarded to `chunk_file_change`.

    Returns:
        Concatenated `DiffChunk` list, in `changes` order.
    """
    chunks: list[DiffChunk] = []
    for change in changes:
        chunks.extend(chunk_file_change(change, tier_threshold=tier_threshold))
    return chunks
