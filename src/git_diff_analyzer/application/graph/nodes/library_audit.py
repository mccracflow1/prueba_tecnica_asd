"""`library_audit` node — non-LLM lens wired into the multi-lens graph.

Reads `state["file_changes"]`, filters to manifest paths via the
registry's `for_change`, dispatches each via the matched parser, fetches
advisories via `VersionAdvisoryPort`, and emits one `Finding` per
affected library.

Severity rules (per the spec):

- Advisory id(s) present → HIGH when ≥ 1 CVE/GHSA, CRITICAL when ≥ 3.
- `is_eol=True` → HIGH.
- `is_outdated=True` → MEDIUM.
- Parser raised `ManifestParserError` → INFO finding carrying the error.

The node is wired as a sibling of the six LLM lens nodes (independent
of `plan_lenses_node` output). It runs exactly once per invocation
because it inspects the full `file_changes` list, not per-chunk data.
That means it doesn't participate in the per-chunk fan-out — it sits
on its own superstep.

Writes to `state`:

- `lens_sections` — one `LensSection` for `library_version_audit`.
- `lens_findings` — same findings (via the `operator.add` reducer).
- `libraries` — the `LibraryRef` list, enriched with the advisory
  metadata (`advisory_ids`, `is_eol`, `is_outdated`, `latest_version`).
  The `synthesize` node copies this into the final `ReviewReport`.
- `warnings` — the advisory adapter's `last_warning` (if any).
"""
from __future__ import annotations

import asyncio
import inspect
from collections.abc import Callable
from pathlib import Path
from typing import Any
from uuid import uuid4

from git_diff_analyzer.application.graph.state import AgentState
from git_diff_analyzer.domain.entities.diff import FileChange
from git_diff_analyzer.domain.entities.lens import LensName
from git_diff_analyzer.domain.entities.library import (
    ECOSYSTEM_FILE_HINTS,
    Ecosystem,
    LibraryRef,
)
from git_diff_analyzer.domain.entities.review_report import (
    Finding,
    FindingLocation,
    LensSection,
    Severity,
)
from git_diff_analyzer.domain.ports.manifest_parser import (
    ManifestParserError,
    ManifestParserRegistry,
)
from git_diff_analyzer.domain.ports.version_advisory import (
    AdvisoryResult,
    VersionAdvisoryPort,
)

# Re-exported via the graph nodes __init__ for convenience.
__all__ = ["make_library_audit_node"]

# Threshold for upgrading a multi-CVE library to CRITICAL.
CRITICAL_ADVISORY_THRESHOLD: int = 3

# Library name used for the library_audit lens (matches the spec).
LIBRARY_AUDIT_LENS: str = LensName.LIBRARY_VERSION_AUDIT.value


def make_library_audit_node(
    registry: ManifestParserRegistry,
    advisory: VersionAdvisoryPort,
) -> Callable[[AgentState], dict[str, Any]]:
    """Build the `library_audit` node.

    Args:
        registry: Dispatcher of manifest parsers. Used to find the
            parser that handles each manifest path.
        advisory: Advisory source (live osv.dev or offline snapshot).

    Returns:
        A LangGraph-compatible callable that takes `AgentState` and
        returns a partial update with the `library_version_audit`
        `LensSection` (and any advisory warnings).
    """

    def library_audit(state: AgentState) -> dict[str, Any]:
        file_changes: list[FileChange] = list(state.get("file_changes") or [])
        if not file_changes:
            return _empty_section_update()

        manifest_changes = [
            change for change in file_changes if _is_manifest_path(change.path)
        ]
        # No manifests → no library audit. The node still emits a
        # `LensSection` so downstream consumers see it in the report.
        if not manifest_changes:
            return _empty_section_update()

        refs, parser_errors = _collect_libraries(
            registry=registry,
            changes=manifest_changes,
            repo_path=str(state.get("repo") or ""),
            base=str(state.get("base") or ""),
            head=str(state.get("head") or ""),
        )

        findings, enriched_refs, warnings = asyncio.run(
            _run_audit(refs=refs, advisory=advisory)
        )

        # Parser errors → INFO findings (one per error).
        for message in parser_errors:
            findings.append(
                _info_finding(
                    summary="manifest parser failed",
                    description=message,
                )
            )

        section = LensSection(
            lens=LIBRARY_AUDIT_LENS,
            summary=(
                f"audited {len(refs)} library refs across "
                f"{len(manifest_changes)} manifest file(s)"
            ),
            findings=findings,
        )

        update: dict[str, Any] = {
            "lens_sections": [section],
            "lens_findings": findings,
            "libraries": enriched_refs,
        }
        if warnings:
            update["warnings"] = warnings
        return update

    return library_audit


async def _run_audit(
    *,
    refs: list[LibraryRef],
    advisory: VersionAdvisoryPort,
) -> tuple[list[Finding], list[LibraryRef], list[str]]:
    """Run the advisory lookup for every `LibraryRef` and emit findings.

    Args:
        refs: Libraries discovered by the parsers.
        advisory: Advisory source (sync or async).

    Returns:
        A `(findings, enriched_refs, warnings)` tuple.
        - `findings`: the audit's `Finding` entries.
        - `enriched_refs`: the input `refs` annotated with the
            advisory's metadata (`advisory_ids`, `is_eol`,
            `is_outdated`, `latest_version`).
        - `warnings`: advisory degradation messages the library_audit
            node forwards to `state["warnings"]`.
    """
    findings: list[Finding] = []
    warnings: list[str] = []
    enriched_refs: list[LibraryRef] = []

    for ref in refs:
        ecosystem = _coerce_ecosystem(ref.ecosystem)
        if ecosystem is None:
            findings.append(
                _info_finding(
                    summary="unknown ecosystem",
                    description=(
                        f"library {ref.name!r} carries unknown ecosystem "
                        f"{ref.ecosystem!r}; skipping advisory lookup"
                    ),
                )
            )
            enriched_refs.append(ref)
            continue

        result = advisory.lookup(
            ecosystem=ecosystem,
            name=ref.name,
            version=ref.current_version,
        )
        # Adapters may return either a sync `AdvisoryResult` or an
        # awaitable. Detect via `inspect.isawaitable`.
        if inspect.isawaitable(result):
            resolved = await result
            warnings_msg = _capture_warning(advisory)
            if warnings_msg:
                warnings.append(warnings_msg)
            result = resolved

        findings.extend(_emit_findings(ref, result))
        enriched_refs.append(_annotate(ref, result))

    return findings, enriched_refs, warnings


def _emit_findings(ref: LibraryRef, result: AdvisoryResult) -> list[Finding]:
    """Build findings for one library based on its advisory result.

    Args:
        ref: The library that was looked up.
        result: The advisory data for the library.

    Returns:
        A list of `Finding` objects (0..3 depending on what tripped):
        - CVE(s) → HIGH (or CRITICAL when ≥ 3).
        - EOL → HIGH.
        - Outdated → MEDIUM.
    """
    out: list[Finding] = []
    location = FindingLocation(
        file_path=ref.manifest_path,
        hunk_header=None,
        start_line=None,
        end_line=None,
    )

    if result.advisory_ids:
        severity = (
            Severity.CRITICAL
            if len(result.advisory_ids) >= CRITICAL_ADVISORY_THRESHOLD
            else Severity.HIGH
        )
        out.append(
            Finding(
                id=uuid4().hex,
                lens=LIBRARY_AUDIT_LENS,
                severity=severity,
                title=f"{ref.name}@{ref.current_version} has known advisories",
                description=(
                    f"{len(result.advisory_ids)} advisory id(s) attached to "
                    f"{ref.ecosystem}/{ref.name}@{ref.current_version}: "
                    f"{', '.join(result.advisory_ids)}"
                ),
                rationale=(
                    "Open-source advisories indicate real-world exploits; "
                    "update to a patched version or apply the upstream fix."
                ),
                location=location,
                suggested_fix=(
                    "Upgrade to the latest version that addresses the listed "
                    "advisories."
                ),
                confidence=0.95,
                evidence=f"{ref.manifest_path}: {ref.name}=={ref.current_version}",
            )
        )

    if result.is_eol:
        out.append(
            Finding(
                id=uuid4().hex,
                lens=LIBRARY_AUDIT_LENS,
                severity=Severity.HIGH,
                title=f"{ref.name}@{ref.current_version} is end-of-life",
                description=(
                    f"{ref.ecosystem}/{ref.name}@{ref.current_version} is no "
                    f"longer maintained by its upstream."
                ),
                rationale=(
                    "EOL libraries stop receiving security patches; migrating "
                    "to an actively-maintained fork or successor is recommended."
                ),
                location=location,
                suggested_fix=(
                    f"Replace with a maintained successor (latest known: "
                    f"{result.latest_version or 'unknown'})."
                ),
                confidence=0.9,
                evidence=f"{ref.manifest_path}: {ref.name}=={ref.current_version}",
            )
        )

    if result.is_outdated and not result.advisory_ids and not result.is_eol:
        # Only emit an outdated finding when no higher-priority signal
        # has already fired — keeps the report tidy.
        out.append(
            Finding(
                id=uuid4().hex,
                lens=LIBRARY_AUDIT_LENS,
                severity=Severity.MEDIUM,
                title=f"{ref.name}@{ref.current_version} is outdated",
                description=(
                    f"{ref.ecosystem}/{ref.name}@{ref.current_version} is not "
                    f"the latest known release ({result.latest_version or '?'})."
                ),
                rationale=(
                    "Running behind the latest release forfeits bug fixes "
                    "and non-security improvements."
                ),
                location=location,
                suggested_fix=(
                    f"Upgrade to {result.latest_version} (or the latest "
                    f"compatible release within your constraints)."
                ),
                confidence=0.7,
                evidence=f"{ref.manifest_path}: {ref.name}=={ref.current_version}",
            )
        )

    return out


def _annotate(ref: LibraryRef, result: AdvisoryResult) -> LibraryRef:
    """Return a copy of `ref` enriched with the advisory's metadata.

    Args:
        ref: The original `LibraryRef`.
        result: The advisory data for the library.

    Returns:
        A new `LibraryRef` with `advisory_ids`, `is_eol`, `is_outdated`,
        and `latest_version` filled in.
    """
    return ref.model_copy(
        update={
            "advisory_ids": list(result.advisory_ids),
            "is_eol": result.is_eol,
            "is_outdated": result.is_outdated,
            "latest_version": result.latest_version,
        }
    )


def _collect_libraries(
    *,
    registry: ManifestParserRegistry,
    changes: list[FileChange],
    repo_path: str,
    base: str,
    head: str,
) -> tuple[list[LibraryRef], list[str]]:
    """Run every parser against the matching manifests.

    Args:
        registry: Parser registry.
        changes: Manifest `FileChange`s.
        repo_path: Absolute path to the git working tree.
        base: Base ref.
        head: Head ref.

    Returns:
        A `(refs, error_messages)` tuple. Errors are aggregated so a
        single bad manifest doesn't crash the whole audit.
    """
    refs: list[LibraryRef] = []
    errors: list[str] = []
    repo = Path(repo_path)
    for change in changes:
        parser = registry.for_change(change)
        if parser is None:
            # Unknown ecosystem — the spec asks for an empty list, not
            # a finding. Other adapters will improve this later.
            continue
        try:
            parsed = parser.parse(
                change=change, repo=repo, base=base, head=head,
            )
        except ManifestParserError as exc:
            errors.append(f"{parser.ecosystem.value} parser failed for {change.path}: {exc}")
            continue
        refs.extend(parsed)
    return refs, errors


def _capture_warning(advisory: VersionAdvisoryPort) -> str | None:
    """Read the adapter's `last_warning` attribute, if any.

    Args:
        advisory: The advisory adapter.

    Returns:
        The adapter's `last_warning` string, or `None` when the adapter
        doesn't expose the attribute (e.g. the offline snapshot adapter).
    """
    return getattr(advisory, "last_warning", None)


def _empty_section_update() -> dict[str, Any]:
    """Return the partial update for the "no manifests to audit" path.

    Returns:
        A state update with an empty `LensSection` and zero findings.
    """
    section = LensSection(
        lens=LIBRARY_AUDIT_LENS,
        summary="no manifests in diff",
        findings=[],
        skipped_reason="no manifest files changed in the diff",
    )
    return {
        "lens_sections": [section],
        "lens_findings": [],
        "libraries": [],
    }


def _is_manifest_path(path: str) -> bool:
    """Return True when `path` matches a known manifest filename.

    Args:
        path: Repo-relative path using forward slashes.

    Returns:
        True when any key in `ECOSYSTEM_FILE_HINTS` matches the
        basename or the suffix pattern (`*.csproj`).
    """
    name = Path(path).name
    if name in ECOSYSTEM_FILE_HINTS:
        return True
    return bool(name.endswith(".csproj"))


def _coerce_ecosystem(value: str) -> Ecosystem | None:
    """Convert a string ecosystem identifier (from `LibraryRef.ecosystem`) to the enum.

    Args:
        value: The string ecosystem identifier.

    Returns:
        The matching `Ecosystem`, or `None` when unknown.
    """
    for member in Ecosystem:
        if member.value == value:
            return member
    return None


def _info_finding(*, summary: str, description: str) -> Finding:
    """Build an INFO `Finding` carrying a one-line description.

    Args:
        summary: Short title (≤ 120 chars).
        description: Human-readable explanation.

    Returns:
        A `Finding` with `severity=INFO` and `confidence=1.0`.
    """
    return Finding(
        id=uuid4().hex,
        lens=LIBRARY_AUDIT_LENS,
        severity=Severity.INFO,
        title=summary[:120],
        description=description,
        rationale="Audit metadata — not an actionable issue.",
        confidence=1.0,
        evidence=None,
    )
