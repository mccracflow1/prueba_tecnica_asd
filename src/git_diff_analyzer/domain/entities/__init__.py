"""Domain entities: immutable Pydantic value objects.

Re-exported symbols come from the individual modules so consumers can do:

    from git_diff_analyzer.domain.entities import ReviewReport, Severity

without depending on the file layout.
"""
from git_diff_analyzer.domain.entities.diff import (
    ChangeKind,
    DiffMetadata,
    FileChange,
    Hunk,
)
from git_diff_analyzer.domain.entities.lens import LensName, LensOutput, LensSpec
from git_diff_analyzer.domain.entities.library import (
    ECOSYSTEM_FILE_HINTS,
    Ecosystem,
    LibraryRef,
)
from git_diff_analyzer.domain.entities.review_report import (
    Finding,
    FindingLocation,
    LensSection,
    ModelUsage,
    ReviewReport,
    Severity,
    ToolMetadata,
    max_severity,
)

__all__ = [
    "ECOSYSTEM_FILE_HINTS",
    "ChangeKind",
    "DiffMetadata",
    "Ecosystem",
    "FileChange",
    "Finding",
    "FindingLocation",
    "Hunk",
    "LensName",
    "LensOutput",
    "LensSection",
    "LensSpec",
    "LibraryRef",
    "ModelUsage",
    "ReviewReport",
    "Severity",
    "ToolMetadata",
    "max_severity",
]
