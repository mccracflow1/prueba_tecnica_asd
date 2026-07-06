"""Dynamic lens planner.

Pure-data logic: given a `DiffScope`, returns a `LensPlan` describing which
lenses to run, how many chunks per lens, and what `max_concurrency` cap to
pass to `RunnableConfig`.

Heuristics (from the locked decision in `exploration.md`):

  - Trivial (≤ 5 changed lines AND 1 file):
      Lenses: bugs_and_defects, best_practices   (sequential — no fan-out)
      Chunks per lens: 1
      max_concurrency: 2

  - Small (≤ 100 changed lines):
      Lenses: all 6 code lenses (library_audit is PR-5)
      Fan-out: parallel
      Chunks per lens: 1
      max_concurrency: 4

  - Medium (≤ 1 000 changed lines):
      Lenses: all 6 code lenses
      Fan-out: parallel
      Chunks per lens: 4
      max_concurrency: 4

  - Large (> 1 000 changed lines OR > 10 files):
      Lenses: all 6 code lenses
      Fan-out: parallel
      Chunks per lens: 8
      max_concurrency: 6

The threshold values live as module constants so future tuning lands in
exactly one place.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from git_diff_analyzer.domain.entities.diff import DiffMetadata, FileChange
from git_diff_analyzer.domain.entities.lens import LensName

# ---------------------------------------------------------------------------
# Heuristic thresholds — keep in one place so the test suite can pin them.
# ---------------------------------------------------------------------------

# Trivial tier: ≤ this many changed lines AND ≤ this many files.
TRIVIAL_MAX_LINES: int = 5
TRIVIAL_MAX_FILES: int = 1

# Small tier upper bound (inclusive).
SMALL_MAX_LINES: int = 100

# Medium tier upper bound (inclusive).
MEDIUM_MAX_LINES: int = 1_000

# Large tier: file-count trigger — diffs touching more than this many files
# skip straight to the LARGE bracket even when the line count is modest.
LARGE_FILE_THRESHOLD: int = 10

# Concurrency caps per tier.
TRIVIAL_MAX_CONCURRENCY: int = 2
SMALL_MAX_CONCURRENCY: int = 4
MEDIUM_MAX_CONCURRENCY: int = 4
LARGE_MAX_CONCURRENCY: int = 6

# Chunks-per-lens caps per tier.
TRIVIAL_CHUNKS_PER_LENS: int = 1
SMALL_CHUNKS_PER_LENS: int = 1
MEDIUM_CHUNKS_PER_LENS: int = 4
LARGE_CHUNKS_PER_LENS: int = 8

# Top languages reported in `DiffScope.primary_languages`.
PRIMARY_LANGUAGE_LIMIT: int = 3


class DiffSize(StrEnum):
    """Closed set of diff-size brackets the planner emits."""

    TRIVIAL = "trivial"
    SMALL = "small"
    MEDIUM = "medium"
    LARGE = "large"


@dataclass(frozen=True)
class DiffScope:
    """Snapshot of a diff's shape; populated by `compute_scope`.

    Attributes:
        total_changed_lines: Sum of insertions + deletions across non-binary
            file changes.
        file_count: Number of non-binary file changes.
        primary_languages: Languages observed, sorted by frequency
            descending. Capped at `PRIMARY_LANGUAGE_LIMIT` entries.
    """

    total_changed_lines: int
    file_count: int
    primary_languages: tuple[str, ...]


@dataclass(frozen=True)
class LensPlan:
    """The planner's decision; drives graph construction + chunking.

    Attributes:
        size: The bracket the diff fell into.
        lenses: Lens identifiers to run (subset of `LensName` for v1).
        chunks_per_lens: Cap on how many chunks each lens receives.
        max_concurrency: Value passed to `RunnableConfig(max_concurrency=…)`.
        parallel: True when lens nodes fan out concurrently. False for the
            trivial tier (which only runs two lenses — fan-out is overhead).
    """

    size: DiffSize
    lenses: tuple[LensName, ...]
    chunks_per_lens: int
    max_concurrency: int
    parallel: bool


# The full 6-lens set used by SMALL/MEDIUM/LARGE. `library_audit` is a
# PR-5 concern and stays out of this tuple until then.
_ALL_CODE_LENSES: tuple[LensName, ...] = (
    LensName.BEST_PRACTICES,
    LensName.IMPROVEMENTS,
    LensName.FEATURE_IDENTIFICATION,
    LensName.BUGS_AND_DEFECTS,
    LensName.MAINTAINABILITY_RISK,
    LensName.FUTURE_PROBLEMS,
)


def compute_scope(metadata: DiffMetadata, changes: list[FileChange]) -> DiffScope:
    """Compute a `DiffScope` from raw diff data.

    Binary files are excluded from both the line count and the file count
    (their insertion/deletion numbers are unavailable to git). Language
    frequencies are derived from `FileChange.language_hint`; entries with a
    `None` hint are dropped.

    Args:
        metadata: Top-level diff metadata. Currently unused (kept on the
            signature for future enrichment, e.g. per-author stats).
        changes: Per-file changes, as emitted by the `GitPort` adapter.

    Returns:
        A `DiffScope` snapshot suitable for `plan_lenses`.
    """
    _ = metadata  # reserved for future fields

    text_changes = [c for c in changes if not c.is_binary]

    total = sum(c.insertions + c.deletions for c in text_changes)

    # Count language frequency (each occurrence counts; a single file change
    # contributes exactly one vote).
    lang_counts: dict[str, int] = {}
    for change in text_changes:
        if change.language_hint:
            lang_counts[change.language_hint] = (
                lang_counts.get(change.language_hint, 0) + 1
            )
    # Sort by count desc, then by language name asc for determinism.
    sorted_langs = sorted(
        lang_counts.items(),
        key=lambda kv: (-kv[1], kv[0]),
    )

    return DiffScope(
        total_changed_lines=total,
        file_count=len(text_changes),
        primary_languages=tuple(
            lang for lang, _ in sorted_langs[:PRIMARY_LANGUAGE_LIMIT]
        ),
    )


def plan_lenses(scope: DiffScope) -> LensPlan:
    """Apply the 4-tier heuristic and return a `LensPlan`.

    Pure function — no side effects, no I/O, easy to unit-test.

    The tier cascade is intentionally ordered from most-restrictive to
    least-restrictive: TRIVIAL first (extra constraint on file_count),
    then SMALL/MEDIUM/LARGE (pure line-count brackets), with LARGE also
    reachable via the file-count threshold.

    Args:
        scope: A `DiffScope` snapshot, typically from `compute_scope`.

    Returns:
        A `LensPlan` describing the lens set, chunk cap, and concurrency
        cap to use downstream.
    """
    # Empty diff — short-circuit to a no-op plan. The graph builder turns
    # this into a synthetic "empty diff" report downstream.
    if scope.total_changed_lines == 0 and scope.file_count == 0:
        return LensPlan(
            size=DiffSize.TRIVIAL,
            lenses=(),
            chunks_per_lens=0,
            max_concurrency=0,
            parallel=False,
        )

    # TRIVIAL — both lines AND files under the threshold.
    if (
        scope.total_changed_lines <= TRIVIAL_MAX_LINES
        and scope.file_count <= TRIVIAL_MAX_FILES
    ):
        return LensPlan(
            size=DiffSize.TRIVIAL,
            lenses=(LensName.BUGS_AND_DEFECTS, LensName.BEST_PRACTICES),
            chunks_per_lens=TRIVIAL_CHUNKS_PER_LENS,
            max_concurrency=TRIVIAL_MAX_CONCURRENCY,
            parallel=False,
        )

    # SMALL
    if scope.total_changed_lines <= SMALL_MAX_LINES:
        return LensPlan(
            size=DiffSize.SMALL,
            lenses=_ALL_CODE_LENSES,
            chunks_per_lens=SMALL_CHUNKS_PER_LENS,
            max_concurrency=SMALL_MAX_CONCURRENCY,
            parallel=True,
        )

    # MEDIUM — pure line-count bracket.
    if (
        scope.total_changed_lines <= MEDIUM_MAX_LINES
        and scope.file_count <= LARGE_FILE_THRESHOLD
    ):
        return LensPlan(
            size=DiffSize.MEDIUM,
            lenses=_ALL_CODE_LENSES,
            chunks_per_lens=MEDIUM_CHUNKS_PER_LENS,
            max_concurrency=MEDIUM_MAX_CONCURRENCY,
            parallel=True,
        )

    # LARGE — reached by either signal: too many lines OR too many files.
    return LensPlan(
        size=DiffSize.LARGE,
        lenses=_ALL_CODE_LENSES,
        chunks_per_lens=LARGE_CHUNKS_PER_LENS,
        max_concurrency=LARGE_MAX_CONCURRENCY,
        parallel=True,
    )


__all__ = [
    "DiffScope",
    "DiffSize",
    "LensPlan",
    "compute_scope",
    "plan_lenses",
]
