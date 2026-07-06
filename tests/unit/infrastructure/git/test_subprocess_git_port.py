"""Tests for the subprocess-backed `GitPort`.

Each test spins up a real git repo in `tmp_path` and exercises the adapter
end-to-end. Tests are skipped when `git` is not on `PATH` (Windows hosts
without git, air-gapped CI).
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from git_diff_analyzer.domain.entities.diff import ChangeKind
from git_diff_analyzer.domain.ports.git_port import GitPort, GitPortError
from git_diff_analyzer.infrastructure.git.subprocess_git_port import (
    SubprocessGitPort,
)

pytestmark = pytest.mark.skipif(
    shutil.which("git") is None,
    reason="git not on PATH",
)


def _init_repo(path: Path) -> None:
    """Initialize a git repo at `path` with a committer identity.

    Args:
        path: Directory to use as the repo root. Created if missing.
    """
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["git", "init", "--initial-branch=main"],
        cwd=str(path),
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"],
        cwd=str(path),
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "Test"],
        cwd=str(path),
        check=True,
        capture_output=True,
        text=True,
    )


def _commit_all(path: Path, message: str) -> str:
    """Stage every change in `path` and commit it.

    Args:
        path: Repo root.
        message: Commit message.

    Returns:
        The full SHA of the new commit.
    """
    subprocess.run(
        ["git", "add", "-A"],
        cwd=str(path),
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["git", "commit", "-m", message],
        cwd=str(path),
        check=True,
        capture_output=True,
        text=True,
    )
    result = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=str(path),
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


class TestSubprocessGitPortProtocol:
    """The adapter satisfies the `GitPort` protocol."""

    def test_isinstance_of_git_port(self) -> None:
        port: GitPort = SubprocessGitPort()
        assert isinstance(port, GitPort)


class TestValidateRefs:
    """`validate_refs` accepts good refs and rejects unknown ones."""

    def test_valid_refs_pass(self, tmp_path: Path) -> None:
        _init_repo(tmp_path)
        (tmp_path / "a.txt").write_text("hello", encoding="utf-8")
        sha = _commit_all(tmp_path, "init")
        port = SubprocessGitPort()
        # Should not raise.
        port.validate_refs(tmp_path, sha, sha)

    def test_unknown_ref_raises(self, tmp_path: Path) -> None:
        _init_repo(tmp_path)
        (tmp_path / "a.txt").write_text("hello", encoding="utf-8")
        sha = _commit_all(tmp_path, "init")
        port = SubprocessGitPort()
        with pytest.raises(GitPortError) as exc_info:
            port.validate_refs(tmp_path, "definitely-not-a-ref", sha)
        assert "base ref" in str(exc_info.value)
        assert "definitely-not-a-ref" in str(exc_info.value)


class TestGetDiff:
    """`get_diff` parses a real two-commit history into `FileChange` objects."""

    def test_first_commit_diff(self, tmp_path: Path) -> None:
        _init_repo(tmp_path)
        (tmp_path / "a.txt").write_text("line1\n", encoding="utf-8")
        head = _commit_all(tmp_path, "add a.txt")

        port = SubprocessGitPort()
        metadata, changes = port.get_diff(repo=tmp_path, base=head, head=head)
        # Diff between a ref and itself is empty.
        assert metadata.total_files == 0
        assert changes == []

    def test_modify_file_diff(self, tmp_path: Path) -> None:
        _init_repo(tmp_path)
        (tmp_path / "a.txt").write_text("line1\nline2\nline3\n", encoding="utf-8")
        base = _commit_all(tmp_path, "v1")
        (tmp_path / "a.txt").write_text("line1\nline2-modified\nline3\n", encoding="utf-8")
        head = _commit_all(tmp_path, "v2")

        port = SubprocessGitPort()
        metadata, changes = port.get_diff(repo=tmp_path, base=base, head=head)

        assert metadata.total_files == 1
        assert metadata.total_insertions == 1
        assert metadata.total_deletions == 1
        assert len(changes) == 1

        change = changes[0]
        assert change.path == "a.txt"
        assert change.kind is ChangeKind.MODIFIED
        assert change.insertions == 1
        assert change.deletions == 1
        assert change.is_binary is False
        assert len(change.hunks) == 1

        hunk = change.hunks[0]
        assert hunk.old_start >= 1
        assert any(line.startswith("+") for line in hunk.lines)
        assert any(line.startswith("-") for line in hunk.lines)

    def test_add_file_diff(self, tmp_path: Path) -> None:
        _init_repo(tmp_path)
        (tmp_path / "empty.txt").write_text("", encoding="utf-8")
        base = _commit_all(tmp_path, "empty")
        (tmp_path / "new.txt").write_text("hello\nworld\n", encoding="utf-8")
        head = _commit_all(tmp_path, "add new.txt")

        port = SubprocessGitPort()
        metadata, changes = port.get_diff(repo=tmp_path, base=base, head=head)
        assert metadata.total_files == 1
        change = changes[0]
        assert change.path == "new.txt"
        assert change.kind is ChangeKind.ADDED
        assert change.deletions == 0
        assert change.insertions == 2
        assert len(change.hunks) >= 1

    def test_delete_file_diff(self, tmp_path: Path) -> None:
        _init_repo(tmp_path)
        (tmp_path / "doomed.txt").write_text("bye\n", encoding="utf-8")
        base = _commit_all(tmp_path, "add doomed")
        (tmp_path / "doomed.txt").unlink()
        head = _commit_all(tmp_path, "delete doomed")

        port = SubprocessGitPort()
        metadata, changes = port.get_diff(repo=tmp_path, base=base, head=head)
        assert metadata.total_files == 1
        change = changes[0]
        assert change.path == "doomed.txt"
        assert change.kind is ChangeKind.DELETED
        assert change.insertions == 0
        assert change.deletions == 1

    def test_language_hint_for_python(self, tmp_path: Path) -> None:
        _init_repo(tmp_path)
        (tmp_path / "module.py").write_text("x = 1\n", encoding="utf-8")
        base = _commit_all(tmp_path, "v1")
        (tmp_path / "module.py").write_text("x = 2\n", encoding="utf-8")
        head = _commit_all(tmp_path, "v2")

        port = SubprocessGitPort()
        _, changes = port.get_diff(repo=tmp_path, base=base, head=head)
        assert changes[0].language_hint == "python"

    def test_unknown_extension_has_no_hint(self, tmp_path: Path) -> None:
        _init_repo(tmp_path)
        (tmp_path / "data.xyz").write_text("1\n", encoding="utf-8")
        base = _commit_all(tmp_path, "v1")
        (tmp_path / "data.xyz").write_text("2\n", encoding="utf-8")
        head = _commit_all(tmp_path, "v2")

        port = SubprocessGitPort()
        _, changes = port.get_diff(repo=tmp_path, base=base, head=head)
        assert changes[0].language_hint is None

    def test_binary_file_marked_binary(self, tmp_path: Path) -> None:
        _init_repo(tmp_path)
        # Make a real binary file (PNG magic bytes + nulls).
        binary = bytes.fromhex(
            "89504e470d0a1a0a0000000d49484452"
            "000000010000000108060000001f15c4"
            "890000000a49444154789c6300010000"
            "0500010d0a2db40000000049454e44ae"
            "426082"
        )
        (tmp_path / "logo.png").write_bytes(binary)
        base = _commit_all(tmp_path, "add binary")
        # Modify binary content.
        (tmp_path / "logo.png").write_bytes(binary + b"\x00\x00")
        head = _commit_all(tmp_path, "modify binary")

        port = SubprocessGitPort()
        _, changes = port.get_diff(repo=tmp_path, base=base, head=head)
        assert len(changes) == 1
        assert changes[0].is_binary is True
        assert changes[0].hunks == []

    def test_multiple_files_sorted_by_path(self, tmp_path: Path) -> None:
        _init_repo(tmp_path)
        # Create three files in non-sorted order.
        (tmp_path / "zeta.txt").write_text("z\n", encoding="utf-8")
        (tmp_path / "alpha.txt").write_text("a\n", encoding="utf-8")
        (tmp_path / "mid.txt").write_text("m\n", encoding="utf-8")
        _commit_all(tmp_path, "v1")
        # Modify all three.
        (tmp_path / "zeta.txt").write_text("z2\n", encoding="utf-8")
        (tmp_path / "alpha.txt").write_text("a2\n", encoding="utf-8")
        (tmp_path / "mid.txt").write_text("m2\n", encoding="utf-8")
        head = _commit_all(tmp_path, "v2")

        port = SubprocessGitPort()
        base = subprocess.run(
            ["git", "rev-parse", "HEAD~1"],
            cwd=str(tmp_path),
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

        _, changes = port.get_diff(repo=tmp_path, base=base, head=head)
        paths = [c.path for c in changes]
        assert paths == sorted(paths)

    def test_non_git_dir_raises(self, tmp_path: Path) -> None:
        # tmp_path with no git init.
        port = SubprocessGitPort()
        with pytest.raises(GitPortError):
            port.get_diff(repo=tmp_path, base="HEAD", head="HEAD")
