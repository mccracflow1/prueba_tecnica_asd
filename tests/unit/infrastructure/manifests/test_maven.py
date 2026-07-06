"""Tests for the Maven/Gradle manifest parser."""
from __future__ import annotations

from pathlib import Path

import pytest

from git_diff_analyzer.domain.entities.diff import ChangeKind, FileChange
from git_diff_analyzer.domain.entities.library import Ecosystem
from git_diff_analyzer.domain.ports.manifest_parser import (
    ManifestParserError,
    ManifestParserPort,
)
from git_diff_analyzer.infrastructure.manifests.maven import MavenParser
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


class TestMavenParserProtocol:
    """`MavenParser` satisfies the protocol."""

    def test_satisfies_protocol(self) -> None:
        assert isinstance(MavenParser(), ManifestParserPort)
        assert MavenParser.ecosystem is Ecosystem.MAVEN


class TestMavenParserMatches:
    """`matches` claims `pom.xml`, `build.gradle`, `build.gradle.kts`."""

    def test_matches(self) -> None:
        assert MavenParser().matches(_change("pom.xml")) is True
        assert MavenParser().matches(_change("build.gradle")) is True
        assert MavenParser().matches(_change("build.gradle.kts")) is True
        assert MavenParser().matches(_change("package.json")) is False


@skipif_no_git
class TestMavenParserPom:
    """`pom.xml` parsing — `<dependency>` extraction."""

    POM_XML = """\
<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0">
    <modelVersion>4.0.0</modelVersion>
    <groupId>com.example</groupId>
    <artifactId>demo</artifactId>
    <version>0.1.0</version>
    <dependencies>
        <dependency>
            <groupId>org.apache.commons</groupId>
            <artifactId>commons-lang3</artifactId>
            <version>3.12.0</version>
        </dependency>
        <dependency>
            <groupId>com.google.guava</groupId>
            <artifactId>guava</artifactId>
            <version>31.0-jre</version>
        </dependency>
    </dependencies>
</project>
"""

    def test_dependencies_extracted(self, tmp_path: Path) -> None:
        repo, head = git_repo_with_manifest(
            tmp_path, "pom.xml", self.POM_XML,
        )
        refs = MavenParser().parse(
            change=_change("pom.xml"),
            repo=repo, base=head, head=head,
        )
        assert {ref.name: ref.current_version for ref in refs} == {
            "org.apache.commons:commons-lang3": "3.12.0",
            "com.google.guava:guava": "31.0-jre",
        }

    POM_WITH_TEST = """\
<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0">
    <dependencies>
        <dependency>
            <groupId>org.junit.jupiter</groupId>
            <artifactId>junit-jupiter</artifactId>
            <version>5.10.0</version>
            <scope>test</scope>
        </dependency>
        <dependency>
            <groupId>org.apache.commons</groupId>
            <artifactId>commons-lang3</artifactId>
            <version>3.12.0</version>
        </dependency>
    </dependencies>
</project>
"""

    def test_scope_test_is_skipped(self, tmp_path: Path) -> None:
        repo, head = git_repo_with_manifest(
            tmp_path, "pom.xml", self.POM_WITH_TEST,
        )
        refs = MavenParser().parse(
            change=_change("pom.xml"),
            repo=repo, base=head, head=head,
        )
        names = {ref.name for ref in refs}
        assert "org.junit.jupiter:junit-jupiter" not in names
        assert "org.apache.commons:commons-lang3" in names

    POM_WITH_PROPERTY = """\
<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0">
    <dependencies>
        <dependency>
            <groupId>com.example</groupId>
            <artifactId>lib</artifactId>
            <version>${lib.version}</version>
        </dependency>
    </dependencies>
</project>
"""

    def test_property_interpolation_is_skipped(self, tmp_path: Path) -> None:
        repo, head = git_repo_with_manifest(
            tmp_path, "pom.xml", self.POM_WITH_PROPERTY,
        )
        refs = MavenParser().parse(
            change=_change("pom.xml"),
            repo=repo, base=head, head=head,
        )
        assert refs == []

    def test_invalid_xml_raises(self, tmp_path: Path) -> None:
        repo, head = git_repo_with_manifest(
            tmp_path, "pom.xml", "<project><dependencies>",
        )
        with pytest.raises(ManifestParserError):
            MavenParser().parse(
                change=_change("pom.xml"),
                repo=repo, base=head, head=head,
            )


@skipif_no_git
class TestMavenParserGradle:
    """`build.gradle` parsing — single-string dep syntax."""

    def test_single_string_deps(self, tmp_path: Path) -> None:
        content = (
            "plugins { id 'java' }\n"
            "dependencies {\n"
            "    implementation 'org.apache.commons:commons-lang3:3.12.0'\n"
            "    implementation \"com.google.guava:guava:31.0-jre\"\n"
            "    testImplementation 'org.junit.jupiter:junit-jupiter:5.10.0'\n"
            "}\n"
        )
        repo, head = git_repo_with_manifest(
            tmp_path, "build.gradle", content,
        )
        refs = MavenParser().parse(
            change=_change("build.gradle"),
            repo=repo, base=head, head=head,
        )
        names = {ref.name for ref in refs}
        assert "org.apache.commons:commons-lang3" in names
        assert "com.google.guava:guava" in names
        # testImplementation is skipped.
        assert "org.junit.jupiter:junit-jupiter" not in names

    def test_property_interpolation_in_gradle(self, tmp_path: Path) -> None:
        content = (
            "dependencies {\n"
            "    implementation 'org.apache.commons:commons-lang3:${lib.version}'\n"
            "}\n"
        )
        repo, head = git_repo_with_manifest(
            tmp_path, "build.gradle", content,
        )
        refs = MavenParser().parse(
            change=_change("build.gradle"),
            repo=repo, base=head, head=head,
        )
        assert refs == []

    def test_build_gradle_kts_uses_same_syntax(self, tmp_path: Path) -> None:
        content = (
            "dependencies {\n"
            "    implementation(\"org.apache.commons:commons-lang3:3.12.0\")\n"
            "}\n"
        )
        repo, head = git_repo_with_manifest(
            tmp_path, "build.gradle.kts", content,
        )
        refs = MavenParser().parse(
            change=_change("build.gradle.kts"),
            repo=repo, base=head, head=head,
        )
        assert {ref.name for ref in refs} == {"org.apache.commons:commons-lang3"}
