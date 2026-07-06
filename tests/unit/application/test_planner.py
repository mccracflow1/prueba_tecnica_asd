"""Unit tests for the dynamic lens planner (`application.planner`).

The planner is pure-data logic: given a `DiffScope`, it returns a `LensPlan`
describing which lenses to run, how many chunks per lens, and the
`max_concurrency` cap. No I/O, no framework deps — fully unit-testable.

These tests cover each threshold boundary with a named test so a regression
in the heuristic surfaces immediately with a descriptive test ID.
"""
from __future__ import annotations

from git_diff_analyzer.application.planner import (
    DiffScope,
    DiffSize,
    compute_scope,
    plan_lenses,
)
from git_diff_analyzer.domain.entities.diff import ChangeKind, DiffMetadata, FileChange
from git_diff_analyzer.domain.entities.lens import LensName

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _make_change(
    *,
    path: str = "src/example.py",
    insertions: int = 1,
    deletions: int = 1,
    is_binary: bool = False,
    language_hint: str | None = "python",
) -> FileChange:
    """Build a minimal `FileChange` for planner tests."""
    return FileChange(
        path=path,
        kind=ChangeKind.MODIFIED,
        insertions=insertions,
        deletions=deletions,
        is_binary=is_binary,
        hunks=[],
        language_hint=language_hint,
    )


def _metadata(file_count: int = 1) -> DiffMetadata:
    """Build a minimal `DiffMetadata` for planner tests."""
    return DiffMetadata(
        repo="/tmp/repo",
        base="HEAD~1",
        head="HEAD",
        total_files=file_count,
        total_insertions=0,
        total_deletions=0,
    )


# ---------------------------------------------------------------------------
# Tier boundary tests — TRIVIAL
# ---------------------------------------------------------------------------


class TestTrivialTier:
    """≤ 5 changed lines AND 1 file → TRIVIAL, sequential, 2 lenses."""

    def test_trivial_single_small_file(self) -> None:
        plan = plan_lenses(
            DiffScope(total_changed_lines=5, file_count=1, primary_languages=("python",)),
        )
        assert plan.size is DiffSize.TRIVIAL
        assert plan.parallel is False
        assert plan.chunks_per_lens == 1
        assert plan.max_concurrency == 2
        assert plan.lenses == (LensName.BUGS_AND_DEFECTS, LensName.BEST_PRACTICES)

    def test_trivial_at_boundary_5_lines(self) -> None:
        plan = plan_lenses(
            DiffScope(total_changed_lines=5, file_count=1, primary_languages=()),
        )
        assert plan.size is DiffSize.TRIVIAL

    def test_trivial_below_boundary_4_lines(self) -> None:
        plan = plan_lenses(
            DiffScope(total_changed_lines=4, file_count=1, primary_languages=()),
        )
        assert plan.size is DiffSize.TRIVIAL

    def test_trivial_2_files_breaks_tier(self) -> None:
        # 2 files pushes us out of trivial even when lines ≤ 5.
        plan = plan_lenses(
            DiffScope(total_changed_lines=5, file_count=2, primary_languages=()),
        )
        assert plan.size is not DiffSize.TRIVIAL


# ---------------------------------------------------------------------------
# Tier boundary tests — SMALL
# ---------------------------------------------------------------------------


class TestSmallTier:
    """≤ 100 changed lines → SMALL, parallel, all 6 lenses, 1 chunk/lens."""

    def test_small_under_100_lines(self) -> None:
        plan = plan_lenses(
            DiffScope(total_changed_lines=99, file_count=3, primary_languages=()),
        )
        assert plan.size is DiffSize.SMALL
        assert plan.parallel is True
        assert plan.chunks_per_lens == 1
        assert plan.max_concurrency == 4
        assert plan.lenses == (
            LensName.BEST_PRACTICES,
            LensName.IMPROVEMENTS,
            LensName.FEATURE_IDENTIFICATION,
            LensName.BUGS_AND_DEFECTS,
            LensName.MAINTAINABILITY_RISK,
            LensName.FUTURE_PROBLEMS,
        )

    def test_small_at_boundary_99_lines(self) -> None:
        plan = plan_lenses(
            DiffScope(total_changed_lines=99, file_count=10, primary_languages=()),
        )
        assert plan.size is DiffSize.SMALL


# ---------------------------------------------------------------------------
# Tier boundary tests — MEDIUM
# ---------------------------------------------------------------------------


class TestMediumTier:
    """≤ 1000 changed lines → MEDIUM, parallel, all 6 lenses, 4 chunks/lens."""

    def test_medium_at_boundary_100_lines(self) -> None:
        # Boundary check: 100 lines is the FIRST medium tier value
        # (small uses <= 100, medium uses <= 1000, so 100 lines → SMALL).
        plan = plan_lenses(
            DiffScope(total_changed_lines=100, file_count=2, primary_languages=()),
        )
        assert plan.size is DiffSize.SMALL

    def test_medium_at_101_lines(self) -> None:
        plan = plan_lenses(
            DiffScope(total_changed_lines=101, file_count=2, primary_languages=()),
        )
        assert plan.size is DiffSize.MEDIUM

    def test_medium_under_1000_lines(self) -> None:
        plan = plan_lenses(
            DiffScope(total_changed_lines=999, file_count=5, primary_languages=()),
        )
        assert plan.size is DiffSize.MEDIUM
        assert plan.parallel is True
        assert plan.chunks_per_lens == 4
        assert plan.max_concurrency == 4


# ---------------------------------------------------------------------------
# Tier boundary tests — LARGE
# ---------------------------------------------------------------------------


class TestLargeTier:
    """Either > 1000 changed lines OR > 10 files → LARGE, parallel, 6 lenses, 8 chunks."""

    def test_large_at_boundary_1000_lines(self) -> None:
        # 1000 lines with ≤ 10 files → MEDIUM (boundary belongs to MEDIUM,
        # since the bracket is `<= 1000`).
        plan = plan_lenses(
            DiffScope(total_changed_lines=1000, file_count=5, primary_languages=()),
        )
        assert plan.size is DiffSize.MEDIUM

    def test_large_at_1001_lines(self) -> None:
        plan = plan_lenses(
            DiffScope(total_changed_lines=1001, file_count=5, primary_languages=()),
        )
        assert plan.size is DiffSize.LARGE

    def test_large_over_1000_lines(self) -> None:
        plan = plan_lenses(
            DiffScope(total_changed_lines=5000, file_count=20, primary_languages=()),
        )
        assert plan.size is DiffSize.LARGE
        assert plan.parallel is True
        assert plan.chunks_per_lens == 8
        assert plan.max_concurrency == 6

    def test_large_triggered_by_file_count(self) -> None:
        # 200 lines BUT 11 files → LARGE (>10 file rule)
        plan = plan_lenses(
            DiffScope(total_changed_lines=200, file_count=11, primary_languages=()),
        )
        assert plan.size is DiffSize.LARGE


# ---------------------------------------------------------------------------
# Empty scope tests
# ---------------------------------------------------------------------------


class TestEmptyScope:
    """Empty diff (zero lines, zero files) → TRIVIAL with no lenses."""

    def test_empty_diff_zero_lines_zero_files(self) -> None:
        plan = plan_lenses(
            DiffScope(total_changed_lines=0, file_count=0, primary_languages=()),
        )
        assert plan.size is DiffSize.TRIVIAL
        assert plan.lenses == ()
        assert plan.chunks_per_lens == 0
        assert plan.max_concurrency == 0
        assert plan.parallel is False


# ---------------------------------------------------------------------------
# compute_scope() — derive DiffScope from raw diff data
# ---------------------------------------------------------------------------


class TestComputeScope:
    """`compute_scope` derives a `DiffScope` from raw `DiffMetadata + FileChange[]`."""

    def test_compute_scope_skips_binary(self) -> None:
        changes = [
            _make_change(path="src/a.py", insertions=10, deletions=5, is_binary=False),
            _make_change(path="assets/logo.png", is_binary=True),
        ]
        scope = compute_scope(_metadata(file_count=2), changes)
        # Binary file is excluded from line count and file count.
        assert scope.total_changed_lines == 15
        assert scope.file_count == 1

    def test_compute_scope_language_frequency(self) -> None:
        changes = [
            _make_change(path="a.py", language_hint="python"),
            _make_change(path="b.py", language_hint="python"),
            _make_change(path="c.go", language_hint="go"),
        ]
        scope = compute_scope(_metadata(file_count=3), changes)
        # Most-frequent language first.
        assert scope.primary_languages[0] == "python"
        assert "go" in scope.primary_languages

    def test_compute_scope_empty_changes(self) -> None:
        scope = compute_scope(_metadata(file_count=0), [])
        assert scope.total_changed_lines == 0
        assert scope.file_count == 0
        assert scope.primary_languages == ()

    def test_compute_scope_language_capped_at_three(self) -> None:
        changes = [
            _make_change(path=f"{name}.{ext}", language_hint=lang)
            for name, ext, lang in [
                ("a", "py", "python"),
                ("b", "py", "python"),
                ("c", "go", "go"),
                ("d", "go", "go"),
                ("e", "rs", "rust"),
                ("f", "ts", "typescript"),
                ("g", "rb", "ruby"),
            ]
        ]
        scope = compute_scope(_metadata(file_count=7), changes)
        assert len(scope.primary_languages) == 3

    def test_compute_scope_sums_insertions_and_deletions(self) -> None:
        changes = [
            _make_change(path="a.py", insertions=3, deletions=2),
            _make_change(path="b.py", insertions=7, deletions=4),
        ]
        scope = compute_scope(_metadata(file_count=2), changes)
        assert scope.total_changed_lines == 16  # 5 + 11

    def test_compute_scope_drops_none_language_hint(self) -> None:
        changes = [
            _make_change(path="a.py", language_hint=None),
            _make_change(path="b.py", language_hint="python"),
        ]
        scope = compute_scope(_metadata(file_count=2), changes)
        assert scope.primary_languages == ("python",)
