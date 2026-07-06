"""Subprocess-backed `GitPort` implementation.

Two-phase strategy:
    1. `git diff --numstat <base>..<head>` — enumerate changed files and their
       insertion/deletion counts. Mark `ChangeKind.BINARY` when numstat
       reports `-` `-` (git's convention for binary files).
    2. For each non-binary file, `git diff --unified=3 --no-color --no-renames
       <base>..<head> -- <path>` and parse the `@@ … @@` hunk headers.

`--unified=3` keeps hunk headers compact while still giving the lenses
enough context for code review (the `--unified=3` choice is justified in
`openspec/changes/multi-agent-git-diff-analyzer/exploration.md`).

This adapter is intentionally minimal — no caching, no retries, no streaming.
Those concerns land in later PRs.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from git_diff_analyzer.domain.entities.diff import (
    ChangeKind,
    DiffMetadata,
    FileChange,
    Hunk,
)
from git_diff_analyzer.domain.ports.git_port import GitPortError

# Reject files larger than 1 MB to avoid runaway chunks.
MAX_FILE_BYTES = 1_000_000

# Per-file line-count safety net for hunks that look well-formed but huge.
MAX_DIFF_LINES = 50_000

# Extension → language hint map. Kept tiny on purpose; everything else
# resolves to `None` and the planner / lens prompt falls back gracefully.
_LANGUAGE_MAP: dict[str, str] = {
    ".py": "python",
    ".ts": "typescript",
    ".tsx": "tsx",
    ".js": "javascript",
    ".jsx": "jsx",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".go": "go",
    ".rs": "rust",
    ".java": "java",
    ".kt": "kotlin",
    ".cs": "csharp",
    ".rb": "ruby",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".cxx": "cpp",
    ".c": "c",
    ".h": "c",
    ".hpp": "cpp",
    ".hxx": "cpp",
    ".sql": "sql",
    ".sh": "shell",
    ".bash": "shell",
    ".zsh": "shell",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".toml": "toml",
    ".json": "json",
    ".md": "markdown",
    ".mdx": "markdown",
}

# `@@ -<old_start>[,<old_lines>] +<new_start>[,<new_lines>] @@ <ctx>`
_HUNK_RE = re.compile(
    r"^@@ -(?P<old_start>\d+)(?:,(?P<old_lines>\d+))? "
    r"\+(?P<new_start>\d+)(?:,(?P<new_lines>\d+))? @@",
)


def _language_for(path: str) -> str | None:
    """Best-effort language hint from a file extension.

    Args:
        path: Repo-relative path using forward slashes.

    Returns:
        A language identifier (e.g. `'python'`) or `None` if the extension
        is unknown.
    """
    dot = path.rfind(".")
    slash = path.rfind("/")
    if dot == -1 or dot < slash:
        return None
    return _LANGUAGE_MAP.get(path[dot:].lower())


def _run_git(
    args: list[str],
    *,
    repo: Path,
    timeout: int,
) -> str:
    """Run a git command and return stdout, raising `GitPortError` on failure.

    Args:
        args: Arguments to pass after `git`.
        repo: Repo working directory.
        timeout: Subprocess timeout in seconds.

    Returns:
        Stripped stdout decoded as UTF-8 with replacement.

    Raises:
        GitPortError: When git is not on PATH, when the subprocess exits
            non-zero, when it times out, or when the repo does not exist.
    """
    if shutil.which("git") is None:
        raise GitPortError("git executable not found on PATH")

    if not repo.exists():
        raise GitPortError(f"repo path does not exist: {repo}")

    cmd = ["git", *args]
    try:
        result = subprocess.run(
            cmd,
            cwd=str(repo),
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise GitPortError("git executable not found on PATH") from exc
    except subprocess.TimeoutExpired as exc:
        raise GitPortError(
            f"git {' '.join(args)} timed out after {timeout}s in {repo}"
        ) from exc
    except subprocess.CalledProcessError as exc:
        stderr = (exc.stderr or "").strip()
        message = f"git {' '.join(args)} failed in {repo}"
        if stderr:
            message = f"{message}: {stderr}"
        raise GitPortError(message) from exc

    return result.stdout


def _classify_change(insertions: int, deletions: int, path: str) -> ChangeKind:
    """Map numstat counts to a `ChangeKind`.

    Pure additions with no deletions are reported as ADDED, pure deletions
    as DELETED, otherwise MODIFIED. Renames/copies are detected upstream by
    git's `-M`/`-C` machinery — when callers pass `--find-renames` they get
    the rename path encoded in the old_path field (deferred to PR-3+).

    Args:
        insertions: Net insertions from `--numstat`.
        deletions: Net deletions from `--numstat`.
        path: Repo-relative path.

    Returns:
        The corresponding `ChangeKind`.
    """
    _ = path  # path is reserved for future classifier rules.
    if insertions > 0 and deletions == 0:
        return ChangeKind.ADDED
    if insertions == 0 and deletions > 0:
        return ChangeKind.DELETED
    return ChangeKind.MODIFIED


def _parse_hunks(diff_text: str) -> list[Hunk]:
    """Parse the body of `git diff --unified=3 --no-color` into `Hunk` list.

    The input is expected to be the full output of a single per-file
    invocation, starting with `diff --git …`. Lines that are not part of a
    hunk (the `diff --git`, `index`, `---`, `+++` headers) are skipped.

    Args:
        diff_text: Raw `git diff` output.

    Returns:
        Ordered list of `Hunk` objects.
    """
    hunks: list[Hunk] = []
    current: Hunk | None = None

    for raw in diff_text.splitlines():
        if raw.startswith("diff --git"):
            current = None
            continue
        if raw.startswith("index "):
            continue
        if raw.startswith("--- ") or raw.startswith("+++ "):
            continue

        if raw.startswith("@@"):
            match = _HUNK_RE.match(raw)
            if match is None:
                # Malformed header — bail out of this hunk but keep parsing.
                current = None
                continue
            current = Hunk(
                header=raw,
                old_start=int(match.group("old_start")),
                old_lines=int(match.group("old_lines") or 1),
                new_start=int(match.group("new_start")),
                new_lines=int(match.group("new_lines") or 1),
                lines=[],
            )
            hunks.append(current)
            continue

        if current is None:
            # Lines outside a hunk (e.g. mode changes, binary markers) — skip.
            continue

        if raw and raw[0] in (" ", "+", "-"):
            current.lines.append(raw)
        elif raw.startswith("\\"):
            # `\ No newline at end of file` — git emits this with a leading
            # backslash. Keep it attached to the current hunk.
            current.lines.append(raw)

    return hunks


class SubprocessGitPort:
    """Subprocess-backed `GitPort`.

    Each `get_diff` call shells out to git. The adapter is stateless and
    safe to share across threads as long as no caller mutates `repo`,
    `base`, or `head` concurrently with a single instance — but in practice
    PR-3+ builds one port per request, so the simplest `__init__` is fine.

    Args:
        timeout: Per-invocation subprocess timeout in seconds. Defaults to 30.
    """

    def __init__(self, *, timeout: int = 30) -> None:
        """Initialize the port with a subprocess timeout in seconds."""
        self._timeout = timeout

    def get_diff(
        self,
        *,
        repo: Path,
        base: str,
        head: str,
    ) -> tuple[DiffMetadata, list[FileChange]]:
        """Return the parsed diff between `base` and `head` for `repo`.

        Args:
            repo: Absolute path to the git working tree.
            base: Base ref — commit SHA, branch, or tag.
            head: Head ref — commit SHA, branch, or tag.

        Returns:
            A `(DiffMetadata, list[FileChange])` pair. `FileChange` entries
            are sorted by `path` for deterministic downstream chunking.

        Raises:
            GitPortError: When refs are invalid, git is missing, the repo
                is not a git worktree, or git exits non-zero.
        """
        self.validate_refs(repo, base, head)

        numstat_text = _run_git(
            ["diff", "--numstat", f"{base}..{head}"],
            repo=repo,
            timeout=self._timeout,
        )

        # Phase 1 — parse numstat into raw tuples.
        raw_entries: list[tuple[str, str, str]] = []
        total_insertions = 0
        total_deletions = 0
        for line in numstat_text.splitlines():
            if not line.strip():
                continue
            parts = line.split("\t")
            if len(parts) != 3:
                # Malformed numstat row — be loud rather than silent.
                raise GitPortError(f"unexpected --numstat row: {line!r}")
            ins_raw, del_raw, path = parts
            raw_entries.append((ins_raw, del_raw, path))
            if ins_raw == "-" or del_raw == "-":
                # Binary — counts are unavailable.
                continue
            total_insertions += int(ins_raw)
            total_deletions += int(del_raw)

        # Phase 2 — per-file diff for the parseable ones.
        file_changes: list[FileChange] = []
        for ins_raw, del_raw, path in raw_entries:
            is_binary = ins_raw == "-" or del_raw == "-"
            insertions = 0 if is_binary else int(ins_raw)
            deletions = 0 if is_binary else int(del_raw)
            kind = ChangeKind.BINARY if is_binary else _classify_change(
                insertions, deletions, path,
            )

            if is_binary:
                file_changes.append(
                    FileChange(
                        path=path,
                        kind=kind,
                        insertions=0,
                        deletions=0,
                        is_binary=True,
                        hunks=[],
                        language_hint=_language_for(path),
                    )
                )
                continue

            diff_text = _run_git(
                [
                    "diff",
                    "--unified=3",
                    "--no-color",
                    "--no-renames",
                    f"{base}..{head}",
                    "--",
                    path,
                ],
                repo=repo,
                timeout=self._timeout,
            )

            if diff_text.count("\n") > MAX_DIFF_LINES:
                # Pathological case — surface as binary so the chunker skips it.
                file_changes.append(
                    FileChange(
                        path=path,
                        kind=ChangeKind.BINARY,
                        insertions=insertions,
                        deletions=deletions,
                        is_binary=True,
                        hunks=[],
                        language_hint=_language_for(path),
                    )
                )
                continue

            hunks = _parse_hunks(diff_text)
            file_changes.append(
                FileChange(
                    path=path,
                    kind=kind,
                    insertions=insertions,
                    deletions=deletions,
                    is_binary=False,
                    hunks=hunks,
                    language_hint=_language_for(path),
                )
            )

        file_changes.sort(key=lambda change: change.path)

        metadata = DiffMetadata(
            repo=str(repo.resolve()),
            base=base,
            head=head,
            total_files=len(file_changes),
            total_insertions=total_insertions,
            total_deletions=total_deletions,
        )
        return metadata, file_changes

    def validate_refs(self, repo: Path, base: str, head: str) -> None:
        """Verify that `base` and `head` resolve to real refs in `repo`.

        Args:
            repo: Absolute path to the git working tree.
            base: Base ref — commit SHA, branch, or tag.
            head: Head ref — commit SHA, branch, or tag.

        Raises:
            GitPortError: If either ref does not resolve, with a message
                that names the offending ref.
        """
        for label, ref in (("base", base), ("head", head)):
            try:
                _run_git(
                    ["rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"],
                    repo=repo,
                    timeout=self._timeout,
                )
            except GitPortError as exc:
                raise GitPortError(
                    f"{label} ref {ref!r} is not a valid commit in {repo}: {exc}"
                ) from exc
