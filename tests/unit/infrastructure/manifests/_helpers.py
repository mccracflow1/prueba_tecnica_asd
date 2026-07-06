"""Shared helpers for manifest-parser unit tests.

Each parser is exercised end-to-end through `git show` against a real
tmp git repo — that's the only honest way to cover the I/O seam. The
helper centralises the repo init / commit dance so every test stays
focused on the parser's *parsing* behaviour.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

skipif_no_git = pytest.mark.skipif(
    shutil.which("git") is None,
    reason="git not on PATH",
)


def _init_repo(path: Path) -> None:
    """Initialise a tmp git repo with a committer identity.

    Args:
        path: Repo root (created if missing).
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
    """Stage and commit everything in `path`.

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


def write_manifest(repo: Path, relative_path: str, content: str) -> None:
    """Write a manifest file inside `repo` (creates parent dirs).

    Args:
        repo: Repo root.
        relative_path: Path relative to the repo root.
        content: File content (utf-8).
    """
    target = repo / relative_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def git_repo_with_manifest(
    tmp_path: Path,
    relative_path: str,
    content: str,
    *,
    commit_message: str = "add manifest",
) -> tuple[Path, str]:
    """Initialise a repo, write one manifest, commit it.

    Args:
        tmp_path: Pytest tmp dir (used as the repo root).
        relative_path: Manifest path relative to the repo root.
        content: Manifest content.
        commit_message: Commit message.

    Returns:
        `(repo_path, head_sha)`.
    """
    _init_repo(tmp_path)
    write_manifest(tmp_path, relative_path, content)
    head = _commit_all(tmp_path, commit_message)
    return tmp_path, head


__all__ = [
    "git_repo_with_manifest",
    "skipif_no_git",
    "write_manifest",
]
