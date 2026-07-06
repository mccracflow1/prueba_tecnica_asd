"""Tests for the Go module parser."""
from __future__ import annotations

from pathlib import Path

from git_diff_analyzer.domain.entities.diff import ChangeKind, FileChange
from git_diff_analyzer.domain.entities.library import Ecosystem
from git_diff_analyzer.domain.ports.manifest_parser import ManifestParserPort
from git_diff_analyzer.infrastructure.manifests.go import GoParser
from tests.unit.infrastructure.manifests._helpers import (
    git_repo_with_manifest,
    skipif_no_git,
)


def _change(path: str) -> FileChange:
    """Build a `FileChange` for `path`."""
    return FileChange(
        path=path,
        kind=ChangeKind.MODIFIED,
        insertions=0,
        deletions=0,
        is_binary=False,
        hunks=[],
    )


class TestGoParserProtocol:
    """`GoParser` satisfies the protocol."""

    def test_satisfies_protocol(self) -> None:
        assert isinstance(GoParser(), ManifestParserPort)
        assert GoParser.ecosystem is Ecosystem.GO


class TestGoParserMatches:
    """`matches` claims `go.mod` and `go.sum`."""

    def test_matches(self) -> None:
        assert GoParser().matches(_change("go.mod")) is True
        assert GoParser().matches(_change("go.sum")) is True
        assert GoParser().matches(_change("Cargo.toml")) is False


@skipif_no_git
class TestGoParserMod:
    """`go.mod` parsing — single-line + multi-line require blocks."""

    def test_require_block_extracts_modules(self, tmp_path: Path) -> None:
        content = (
            "module example.com/demo\n"
            "\n"
            "go 1.22\n"
            "\n"
            "require (\n"
            "\tgithub.com/stretchr/testify v1.8.0\n"
            "\tgithub.com/sirupsen/logrus v1.9.0 // indirect\n"
            ")\n"
        )
        repo, head = git_repo_with_manifest(
            tmp_path, "go.mod", content,
        )
        refs = GoParser().parse(
            change=_change("go.mod"),
            repo=repo, base=head, head=head,
        )
        names = {ref.name for ref in refs}
        assert names == {
            "github.com/stretchr/testify",
            "github.com/sirupsen/logrus",
        }
        versions = {ref.name: ref.current_version for ref in refs}
        assert versions["github.com/stretchr/testify"] == "v1.8.0"

    def test_single_line_require(self, tmp_path: Path) -> None:
        content = (
            "module example.com/demo\n"
            "\n"
            "go 1.22\n"
            "\n"
            'require github.com/pkg/errors v0.9.1\n'
        )
        repo, head = git_repo_with_manifest(
            tmp_path, "go.mod", content,
        )
        refs = GoParser().parse(
            change=_change("go.mod"),
            repo=repo, base=head, head=head,
        )
        assert len(refs) == 1
        assert refs[0].name == "github.com/pkg/errors"
        assert refs[0].current_version == "v0.9.1"

    def test_pseudo_version_kept_verbatim(self, tmp_path: Path) -> None:
        content = (
            "module example.com/demo\n"
            "\n"
            "go 1.22\n"
            "\n"
            "require (\n"
            "\tgithub.com/example/repo v0.0.0-20210101120000-abcdef123456\n"
            ")\n"
        )
        repo, head = git_repo_with_manifest(
            tmp_path, "go.mod", content,
        )
        refs = GoParser().parse(
            change=_change("go.mod"),
            repo=repo, base=head, head=head,
        )
        assert refs[0].current_version == "v0.0.0-20210101120000-abcdef123456"

    def test_self_module_is_skipped(self, tmp_path: Path) -> None:
        content = (
            "module example.com/demo\n"
            "\n"
            "go 1.22\n"
            "\n"
            "require example.com/demo/sub v1.0.0\n"
        )
        repo, head = git_repo_with_manifest(
            tmp_path, "go.mod", content,
        )
        refs = GoParser().parse(
            change=_change("go.mod"),
            repo=repo, base=head, head=head,
        )
        # The `example.com/demo/sub` line — a self-reference — is
        # dropped by our parser only when `module` exactly equals
        # the project module. Here it doesn't, so we keep it. The
        # important assertion is that `example.com/demo` (the bare
        # `module` declaration) is never emitted.
        names = {ref.name for ref in refs}
        assert "example.com/demo" not in names


@skipif_no_git
class TestGoParserSum:
    """`go.sum` parsing — `module version hash hash` lines."""

    def test_sum_lines_yield_modules(self, tmp_path: Path) -> None:
        content = (
            "github.com/stretchr/testify v1.8.0 h1:aaaa= h2:bbbb=\n"
            "github.com/sirupsen/logrus v1.9.0 h1:cccc= h2:dddd=\n"
        )
        repo, head = git_repo_with_manifest(
            tmp_path, "go.sum", content,
        )
        refs = GoParser().parse(
            change=_change("go.sum"),
            repo=repo, base=head, head=head,
        )
        assert len(refs) == 2
        assert {ref.name for ref in refs} == {
            "github.com/stretchr/testify",
            "github.com/sirupsen/logrus",
        }
        # Both deps are duplicated in go.sum (h1 + h2) — we keep only
        # the first occurrence.
        assert len(refs) == 2
