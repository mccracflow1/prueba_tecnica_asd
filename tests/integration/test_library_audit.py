"""End-to-end integration test for the library-version audit slice.

Two scenarios:

1. Offline snapshot path — a `pyproject.toml` change adds `django==2.1.0`.
   The snapshot reports it as both vulnerable (CVE-2019-19844) AND EOL.
   The graph emits a `LensSection` for `library_version_audit` with two
   findings (HIGH severity for the CVE + HIGH for the EOL).
2. Live `osv.dev` path — same repo, but using `OsvDevAdvisory` with
   `respx` mocking the POST response. The graph emits at least one
   `Finding` whose description includes the mocked CVE id.

Both scenarios assert the synthesised `ReviewReport` integrates the
library audit's findings + `libraries[]` with the existing lens
sections.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import httpx
import pytest
import respx

from git_diff_analyzer.application.graph import build_full_graph
from git_diff_analyzer.application.lens_specs import LENS_SPECS
from git_diff_analyzer.domain.entities.lens import LensOutput
from git_diff_analyzer.domain.entities.review_report import (
    ModelUsage,
    ReviewReport,
    Severity,
)
from git_diff_analyzer.domain.ports.report_renderer import RenderFormat
from git_diff_analyzer.infrastructure.advisories.offline_snapshot import (
    OfflineSnapshotAdvisory,
)
from git_diff_analyzer.infrastructure.advisories.osv_dev import (
    OSV_URL,
    OsvDevAdvisory,
)
from git_diff_analyzer.infrastructure.git.subprocess_git_port import (
    SubprocessGitPort,
)
from git_diff_analyzer.infrastructure.manifests import default_registry
from git_diff_analyzer.infrastructure.renderers.json_renderer import JsonRenderer

pytestmark = pytest.mark.skipif(
    shutil.which("git") is None,
    reason="git not on PATH",
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def library_repo(tmp_path: Path) -> tuple[Path, str, str]:
    """Repo with `pyproject.toml` adding `django==2.1.0` in the second commit."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["git", "init", "--initial-branch=main"],
        cwd=str(tmp_path),
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"],
        cwd=str(tmp_path),
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "Test"],
        cwd=str(tmp_path),
        check=True,
        capture_output=True,
        text=True,
    )

    initial = "[project]\nname = 'demo'\nversion = '0.1.0'\n"
    (tmp_path / "pyproject.toml").write_text(initial, encoding="utf-8")
    subprocess.run(
        ["git", "add", "-A"],
        cwd=str(tmp_path),
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["git", "commit", "-m", "v1"],
        cwd=str(tmp_path),
        check=True,
        capture_output=True,
        text=True,
    )
    base = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=str(tmp_path),
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()

    updated = (
        "[project]\n"
        "name = 'demo'\n"
        "version = '0.1.0'\n"
        "dependencies = ['django==2.1.0']\n"
    )
    (tmp_path / "pyproject.toml").write_text(updated, encoding="utf-8")
    subprocess.run(
        ["git", "add", "-A"],
        cwd=str(tmp_path),
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["git", "commit", "-m", "v2 add django 2.1.0"],
        cwd=str(tmp_path),
        check=True,
        capture_output=True,
        text=True,
    )
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=str(tmp_path),
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    return tmp_path, base, head


class _StubGateway:
    """Stub LLM gateway that returns empty `LensOutput` for every call."""

    def __init__(self) -> None:
        """Initialize the stub with an empty call list."""
        self.calls: list[dict[str, object]] = []
        self.deployment: str = "stub-deployment"

    def complete(
        self,
        *,
        system: str,
        user: str,
        schema: type,
    ) -> tuple[LensOutput, ModelUsage]:
        """Return an empty `LensOutput` (no LLM findings)."""
        self.calls.append({"system": system, "user": user, "schema": schema})
        usage = ModelUsage(
            deployment=self.deployment,
            prompt_tokens=10,
            completion_tokens=5,
            latency_ms=2,
        )
        return LensOutput(summary="", findings=[]), usage


def _write_snapshot(path: Path) -> Path:
    """Write an offline snapshot covering `pypi|django|2.1.0`."""
    body = {
        "schema_version": "1",
        "snapshotted_at": "2026-06-01T00:00:00Z",
        "advisories": {
            "pypi|django|2.1.0": {
                "advisory_ids": ["CVE-2019-19844"],
                "is_eol": True,
                "is_outdated": True,
                "latest_version": "4.2.0",
            }
        },
    }
    path.write_text(json.dumps(body), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestLibraryAuditOffline:
    """Offline snapshot path."""

    def test_full_graph_emits_advisory_and_eol_findings(
        self, library_repo: tuple[Path, str, str], tmp_path: Path,
    ) -> None:
        repo, base, head = library_repo

        snapshot_path = _write_snapshot(tmp_path / "snapshot.json")
        adapter = OfflineSnapshotAdvisory(snapshot_path)

        graph = build_full_graph(
            gateway=_StubGateway(),
            git_port=SubprocessGitPort(),
            lens_specs=LENS_SPECS,
            manifest_parsers=default_registry(),
            advisory=adapter,
            renderers={RenderFormat.JSON: JsonRenderer()},
            output_dir=tmp_path,
        )
        result = graph.invoke(
            {"repo": str(repo), "base": base, "head": head},
        )
        report: ReviewReport = result["report"]
        assert isinstance(report, ReviewReport)

        # ---- libraries include django ------------------------------
        assert any(
            lib.name == "django" and lib.current_version == "2.1.0"
            for lib in report.libraries
        )

        # ---- lens_sections contains library_version_audit -----------
        audit_sections = [
            s for s in report.lenses if s.lens == "library_version_audit"
        ]
        assert len(audit_sections) == 1
        section = audit_sections[0]
        assert section.skipped_reason is None

        # ---- ≥ 2 findings (CVE + EOL) -------------------------------
        assert len(section.findings) >= 2

        severities = [finding.severity for finding in section.findings]
        # The CVE finding is HIGH; the EOL finding is also HIGH.
        assert severities.count(Severity.HIGH) >= 2

        # ---- one finding cites the CVE id ---------------------------
        cve_findings = [
            f for f in section.findings
            if "CVE-2019-19844" in (f.description or "")
        ]
        assert len(cve_findings) >= 1

        # ---- total_findings == sum across all sections --------------
        assert report.total_findings == sum(
            len(s.findings) for s in report.lenses
        )


class TestLibraryAuditLive:
    """Live `osv.dev` path (mocked via `respx`)."""

    @respx.mock
    @pytest.mark.asyncio
    async def test_full_graph_uses_osv_response(
        self, library_repo: tuple[Path, str, str], tmp_path: Path,
    ) -> None:
        repo, base, head = library_repo

        respx.post(OSV_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "vulns": [
                        {
                            "id": "GHSA-osvtest",
                            "aliases": ["CVE-2019-19844"],
                        }
                    ]
                },
            )
        )

        adapter = OsvDevAdvisory()
        try:
            graph = build_full_graph(
                gateway=_StubGateway(),
                git_port=SubprocessGitPort(),
                lens_specs=LENS_SPECS,
                manifest_parsers=default_registry(),
                advisory=adapter,
                renderers={RenderFormat.JSON: JsonRenderer()},
                output_dir=tmp_path,
            )
            result = graph.invoke(
                {"repo": str(repo), "base": base, "head": head},
            )
        finally:
            await adapter.aclose()

        report: ReviewReport = result["report"]
        assert isinstance(report, ReviewReport)

        audit_sections = [
            s for s in report.lenses if s.lens == "library_version_audit"
        ]
        assert len(audit_sections) == 1
        section = audit_sections[0]

        # At least one finding should mention the CVE id we mocked.
        cve_findings = [
            f for f in section.findings
            if "CVE-2019-19844" in (f.description or "")
        ]
        assert len(cve_findings) >= 1
        assert any(
            f.severity in {Severity.HIGH, Severity.CRITICAL}
            for f in cve_findings
        )
