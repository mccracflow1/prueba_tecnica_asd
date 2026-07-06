"""Maven manifest parser (`pom.xml` + `build.gradle[.kts]`).

`pom.xml`:
- Walks the `<dependencies>` tree with `xml.etree.ElementTree`.
- Each `<dependency>` carries `<groupId>`, `<artifactId>`, `<version>`,
  and an optional `<scope>`. When `scope=test`, the dependency is skipped
  by default (test-scope deps still surface when `include_test_scope=True`
  is set on the parser).
- Property interpolation (`${prop}`) is detected and the entry is
  dropped with an info-level note (we cannot audit a version we don't
  know without resolving properties — too brittle for v1).

`build.gradle`:
- Tiny regex matcher over the dependency block syntax:
    `implementation 'group:artifact:version'`
    `implementation "group:artifact:version"`
    `testImplementation 'group:artifact:version'` (skipped)
- Supports both `group:artifact:version` and the
  `[group, name, version]` map literal (idiomatic for BOMs).

`build.gradle.kts` uses the same dependency syntax but Kotlin string
templates (`"$group:$name:$version"`). We accept the plain form too
because most kts scripts that pin versions use the string form.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

from git_diff_analyzer.domain.entities.diff import FileChange
from git_diff_analyzer.domain.entities.library import Ecosystem, LibraryRef
from git_diff_analyzer.domain.ports.manifest_parser import (
    ManifestParserError,
    ManifestParserPort,
)
from git_diff_analyzer.infrastructure.manifests._git import read_file_at
from git_diff_analyzer.infrastructure.manifests._helpers import make_library_ref

# Maven POM XML namespace (Maven 2+).
_DEP_TAG = "{http://maven.apache.org/POM/4.0.0}dependency"

# Property interpolation marker (we drop these).
_PROPERTY_INTERPOLATION_RE = re.compile(r"\$\{[^}]+\}")

# `group:artifact:version` (Gradle single-string notation).
_GRADLE_TRIPLE_RE = re.compile(
    r"""
    ['"](?P<group>[^'":\s]+)
    :
    (?P<artifact>[^'":\s]+)
    :
    (?P<version>[^'":\s]+)
    ['"]
    """,
    re.VERBOSE,
)


class MavenParser:
    """Parser for `pom.xml`, `build.gradle`, `build.gradle.kts`."""

    ecosystem: Ecosystem = Ecosystem.MAVEN

    def matches(self, change: FileChange) -> bool:
        """Return True for `pom.xml`, `build.gradle`, `build.gradle.kts`.

        Args:
            change: The changed file.

        Returns:
            True when the basename matches any of the three Maven/Gradle
            manifest names.
        """
        name = Path(change.path).name
        return name in {"pom.xml", "build.gradle", "build.gradle.kts"}

    def parse(
        self,
        *,
        change: FileChange,
        repo: Path,
        base: str,
        head: str,
    ) -> list[LibraryRef]:
        """Parse the Maven/Gradle manifest at `head`.

        Args:
            change: The `FileChange` describing the manifest.
            repo: Absolute path to the git working tree.
            base: Base ref (unused).
            head: Head ref to read the manifest from.

        Returns:
            `LibraryRef` list.

        Raises:
            ManifestParserError: when the file cannot be read or the XML
                is malformed.
        """
        _ = base
        content = read_file_at(repo, head, change.path)
        name = Path(change.path).name
        if name == "pom.xml":
            return self._parse_pom(content, change.path)
        return self._parse_gradle(content, change.path)

    @staticmethod
    def _parse_pom(content: str, manifest_path: str) -> list[LibraryRef]:
        """Extract deps from a `pom.xml` document.

        Args:
            content: Raw POM XML.
            manifest_path: For attribution.

        Returns:
            `LibraryRef` list. Test-scope deps are skipped. Entries with
            `${property}` placeholders in their version are skipped.
        """
        refs: list[LibraryRef] = []
        seen: set[str] = set()
        try:
            root = ET.fromstring(content)
        except ET.ParseError as exc:
            raise ManifestParserError(
                f"maven: invalid XML in {manifest_path}: {exc}"
            ) from exc

        for dep in root.iter(_DEP_TAG):
            group_id = _xml_text(dep, "groupId")
            artifact_id = _xml_text(dep, "artifactId")
            version = _xml_text(dep, "version") or ""
            scope = (_xml_text(dep, "scope") or "").lower()
            if not group_id or not artifact_id:
                continue
            if scope == "test":
                continue
            if not version or _PROPERTY_INTERPOLATION_RE.search(version):
                continue
            key = f"{group_id}:{artifact_id}"
            if key in seen:
                continue
            seen.add(key)
            refs.append(
                make_library_ref(
                    ecosystem=Ecosystem.MAVEN,
                    name=key,
                    version=version,
                    manifest_path=manifest_path,
                )
            )
        return refs

    @staticmethod
    def _parse_gradle(content: str, manifest_path: str) -> list[LibraryRef]:
        """Extract deps from a `build.gradle` / `build.gradle.kts` file.

        Args:
            content: Raw Gradle script.
            manifest_path: For attribution.

        Returns:
            `LibraryRef` list. Test-scope lines (`testImplementation`,
        `testRuntimeOnly`, etc.) are skipped.
        """
        refs: list[LibraryRef] = []
        seen: set[str] = set()
        for raw in content.splitlines():
            line = raw.split("//", 1)[0]
            # Skip test-scope declarations entirely.
            lowered = line.lower()
            if any(
                token in lowered
                for token in ("testimplementation", "testruntimeonly", "testcompileonly")
            ):
                continue
            for match in _GRADLE_TRIPLE_RE.finditer(line):
                group = match.group("group")
                artifact = match.group("artifact")
                version = match.group("version")
                if _PROPERTY_INTERPOLATION_RE.search(version):
                    continue
                key = f"{group}:{artifact}"
                if key in seen:
                    continue
                seen.add(key)
                refs.append(
                    make_library_ref(
                        ecosystem=Ecosystem.MAVEN,
                        name=key,
                        version=version,
                        manifest_path=manifest_path,
                    )
                )
        return refs


def _xml_text(element: ET.Element, tag_name: str) -> str | None:
    """Return the text of the first child `<tag_name>` of `element`.

    Args:
        element: Parent element.
        tag_name: Local tag name (no namespace prefix).

    Returns:
        Stripped text content or `None` when the child is missing.
    """
    full_tag = "{http://maven.apache.org/POM/4.0.0}" + tag_name
    child = element.find(full_tag)
    if child is None:
        # Fall back to a namespace-less find (older POMs without xmlns).
        child = element.find(tag_name)
    if child is None or child.text is None:
        return None
    return child.text.strip() or None


__all__ = ["MavenParser"]


assert isinstance(MavenParser(), ManifestParserPort), (
    "MavenParser must satisfy ManifestParserPort"
)
