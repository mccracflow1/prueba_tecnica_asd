"""Tests for the NuGet manifest parser."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from git_diff_analyzer.domain.entities.diff import ChangeKind, FileChange
from git_diff_analyzer.domain.entities.library import Ecosystem
from git_diff_analyzer.domain.ports.manifest_parser import (
    ManifestParserError,
    ManifestParserPort,
)
from git_diff_analyzer.infrastructure.manifests.nuget import NuGetParser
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


class TestNuGetParserProtocol:
    """`NuGetParser` satisfies the protocol."""

    def test_satisfies_protocol(self) -> None:
        assert isinstance(NuGetParser(), ManifestParserPort)
        assert NuGetParser.ecosystem is Ecosystem.NUGET


class TestNuGetParserMatches:
    """`matches` claims `.csproj` and `packages.lock.json`."""

    def test_matches_csproj(self) -> None:
        assert NuGetParser().matches(_change("MyApp.csproj")) is True

    def test_matches_nested_csproj(self) -> None:
        assert NuGetParser().matches(_change("src/MyApp/MyApp.csproj")) is True

    def test_matches_lockfile(self) -> None:
        assert NuGetParser().matches(_change("packages.lock.json")) is True

    def test_does_not_match(self) -> None:
        assert NuGetParser().matches(_change("package.json")) is False
        assert NuGetParser().matches(_change("Cargo.toml")) is False


@skipif_no_git
class TestNuGetParserCsproj:
    """`.csproj` parsing — `<PackageReference>` extraction."""

    CSPROJ = """\
<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net8.0</TargetFramework>
  </PropertyGroup>
  <ItemGroup>
    <PackageReference Include="Newtonsoft.Json" Version="13.0.3" />
    <PackageReference Include="Serilog" Version="3.0.0" />
    <PackageReference Update="AutoMapper" Version="12.0.0" />
  </ItemGroup>
</Project>
"""

    def test_package_references_extracted(self, tmp_path: Path) -> None:
        repo, head = git_repo_with_manifest(
            tmp_path, "MyApp.csproj", self.CSPROJ,
        )
        refs = NuGetParser().parse(
            change=_change("MyApp.csproj"),
            repo=repo, base=head, head=head,
        )
        versions = {ref.name: ref.current_version for ref in refs}
        assert versions == {
            "Newtonsoft.Json": "13.0.3",
            "Serilog": "3.0.0",
            "AutoMapper": "12.0.0",
        }

    def test_invalid_xml_raises(self, tmp_path: Path) -> None:
        repo, head = git_repo_with_manifest(
            tmp_path, "MyApp.csproj", "<Project><unclosed>",
        )
        with pytest.raises(ManifestParserError):
            NuGetParser().parse(
                change=_change("MyApp.csproj"),
                repo=repo, base=head, head=head,
            )


@skipif_no_git
class TestNuGetParserLockfile:
    """`packages.lock.json` parsing — `dependencies.<id>/<version>` map."""

    def test_dependencies_extracted(self, tmp_path: Path) -> None:
        content = json.dumps(
            {
                "version": 1,
                "dependencies": {
                    "newtonsoft.json/13.0.3": {"resolved": "..."},
                    "serilog/3.0.0": {"resolved": "..."},
                },
            }
        )
        repo, head = git_repo_with_manifest(
            tmp_path, "packages.lock.json", content + "\n",
        )
        refs = NuGetParser().parse(
            change=_change("packages.lock.json"),
            repo=repo, base=head, head=head,
        )
        assert {ref.name: ref.current_version for ref in refs} == {
            "newtonsoft.json": "13.0.3",
            "serilog": "3.0.0",
        }

    def test_invalid_json_raises(self, tmp_path: Path) -> None:
        repo, head = git_repo_with_manifest(
            tmp_path, "packages.lock.json", "{not json",
        )
        with pytest.raises(ManifestParserError):
            NuGetParser().parse(
                change=_change("packages.lock.json"),
                repo=repo, base=head, head=head,
            )
