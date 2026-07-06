"""Shared `git show` helper for manifest parsers.

Each per-ecosystem parser needs to read a manifest at a specific ref.
Centralising the subprocess invocation here keeps the parsers focused on
the actual parsing logic and gives them a single, well-tested I/O seam
to mock in tests.

The helper uses `subprocess` (not `pygit2` / `dulwich`) — same dependency
story as `SubprocessGitPort`. Callers MUST handle the `ManifestParserError`
gracefully.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from git_diff_analyzer.domain.ports.manifest_parser import ManifestParserError

# Per-invocation timeout. Manifests are tiny (≤ a few KB) so 10s is plenty.
DEFAULT_TIMEOUT_SECONDS: int = 10


def read_file_at(repo: Path, ref: str, path: str) -> str:
    """Return the UTF-8 content of `<repo>/<ref>:<path>`.

    Equivalent to `git show <ref>:<path>` but bound to the `ManifestParserError`
    type so parsers can catch and surface a single INFO finding instead of
    letting a `CalledProcessError` leak.

    Args:
        repo: Absolute path to the git working tree.
        ref: Commit-ish (commit SHA, branch, or tag).
        path: Repo-relative path using forward slashes.

    Returns:
        The file content decoded as UTF-8 with replacement on invalid
        bytes. Trailing newlines are preserved (git's `show` keeps them).

    Raises:
        ManifestParserError: when git is missing, the repo doesn't exist,
            the ref is invalid, or the path doesn't exist at the ref.
    """
    if shutil.which("git") is None:
        raise ManifestParserError("git executable not found on PATH")
    if not repo.exists():
        raise ManifestParserError(f"repo path does not exist: {repo}")

    cmd = ["git", "show", f"{ref}:{path}"]
    try:
        result = subprocess.run(
            cmd,
            cwd=str(repo),
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=DEFAULT_TIMEOUT_SECONDS,
        )
    except FileNotFoundError as exc:
        raise ManifestParserError("git executable not found on PATH") from exc
    except subprocess.TimeoutExpired as exc:
        raise ManifestParserError(
            f"git show {ref}:{path} timed out after {DEFAULT_TIMEOUT_SECONDS}s"
        ) from exc
    except subprocess.CalledProcessError as exc:
        stderr = (exc.stderr or "").strip()
        # `git show <ref>:<missing-path>` exits 128 with "fatal: path …"
        # in stderr. The lib user sees a single, helpful exception.
        message = f"git show {ref}:{path} failed"
        if stderr:
            message = f"{message}: {stderr}"
        raise ManifestParserError(message) from exc

    return result.stdout


__all__ = ["DEFAULT_TIMEOUT_SECONDS", "read_file_at"]
