"""Shared helpers used by every ecosystem-specific manifest parser.

Centralising the version-stripping + library-ref construction here keeps
each parser focused on the *unique* parts of its ecosystem (file shape,
key paths, lockfile vs manifest), and gives the suite a single place to
test the bits that don't depend on a specific format.
"""
from __future__ import annotations

import re

from git_diff_analyzer.domain.entities.library import Ecosystem, LibraryRef

# Semver range prefix characters we strip to leave a bare version.
# Per the spec: `^`, `~`, `>=`, `<=`, `>`, `<`, `=`, `==` (npm + cargo use
# the caret/tilde idiom; PyPI uses the PEP 440 operators).
_SEMVER_PREFIX_RE = re.compile(r"^[\^~=<>]+")

# Extra whitespace tolerated between the operator and the version.
_WHITESPACE_RE = re.compile(r"\s+")


def strip_version_specifier(spec: str) -> str:
    """Strip a leading semver / PEP 440 operator from `spec`.

    Examples:
        >>> strip_version_specifier("^2.31.0")
        '2.31.0'
        >>> strip_version_specifier(">=1.2.3")
        '1.2.3'
        >>> strip_version_specifier("~=4.0")
        '4.0'
        >>> strip_version_specifier("  2.31.0  ")
        '2.31.0'

    Args:
        spec: A version specifier expression (or bare version).

    Returns:
        The bare version (or the original string when no operator is
        present). Whitespace is trimmed.
    """
    cleaned = _WHITESPACE_RE.sub("", spec or "")
    cleaned = _SEMVER_PREFIX_RE.sub("", cleaned)
    return cleaned


def make_library_ref(
    *,
    ecosystem: Ecosystem,
    name: str,
    version: str,
    manifest_path: str,
) -> LibraryRef:
    """Build a `LibraryRef` with the bare version (operator stripped).

    Args:
        ecosystem: The ecosystem identifier.
        name: Package name.
        version: Version specifier (will be stripped via
            `strip_version_specifier`).
        manifest_path: Repo-relative path of the manifest the entry came
            from.

    Returns:
        A `LibraryRef` populated with the bare version.
    """
    bare_version = strip_version_specifier(version)
    return LibraryRef(
        ecosystem=ecosystem.value,
        name=name,
        current_version=bare_version,
        manifest_path=manifest_path,
        is_outdated=False,
    )


__all__ = ["make_library_ref", "strip_version_specifier"]
