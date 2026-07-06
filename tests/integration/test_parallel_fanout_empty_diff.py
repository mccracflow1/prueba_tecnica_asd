"""Integration test for the empty-diff short-circuit in `build_full_graph`.

When `repo` has no changes between `base` and `head`, the `prepare_diff`
node short-circuits with a stub `ReviewReport`. The full graph pipeline
never invokes any lens worker; the planner emits an empty `LensPlan`;
and `state["warnings"]` carries the empty-diff warning all the way to
the synthesized report.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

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
from git_diff_analyzer.infrastructure.git.subprocess_git_port import (
    SubprocessGitPort,
)
from git_diff_analyzer.infrastructure.manifests import default_registry
from git_diff_analyzer.infrastructure.renderers.json_renderer import JsonRenderer

pytestmark = pytest.mark.skipif(
    shutil.which("git") is None,
    reason="git not on PATH",
)


class _StubGateway:
    """Stub LLM that fails loudly if any lens is invoked.

    The empty-diff short-circuit means no lens worker runs. If any lens
    node is invoked, this stub raises to surface the regression.
    """

    def __init__(self) -> None:
        """Initialize with an empty call list."""
        self.calls: list[dict[str, object]] = []
        self.deployment: str = "stub-deployment"

    def complete(
        self,
        *,
        system: str,
        user: str,
        schema: type,
    ) -> tuple[LensOutput, ModelUsage]:
        """Record the call and raise — no lens should be invoked."""
        self.calls.append({"system": system, "user": user, "schema": schema})
        raise AssertionError(
            "StubGateway: lens should not be invoked for empty diff",
        )


@pytest.fixture()
def empty_diff_repo(tmp_path: Path) -> tuple[Path, str]:
    """Create a tmp git repo with a single commit and no diff between refs."""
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
    (tmp_path / "README.md").write_text("# Project\n", encoding="utf-8")
    subprocess.run(
        ["git", "add", "-A"],
        cwd=str(tmp_path),
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["git", "commit", "-m", "init"],
        cwd=str(tmp_path),
        check=True,
        capture_output=True,
        text=True,
    )
    sha = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=str(tmp_path),
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()

    return tmp_path, sha


class TestEmptyDiffFanout:
    """Empty diff → no lens worker runs; report has no lens sections."""

    def test_empty_diff_produces_empty_lens_sections(
        self,
        empty_diff_repo: tuple[Path, str],
        tmp_path: Path,
    ) -> None:
        repo, sha = empty_diff_repo

        stub = _StubGateway()
        snapshot = tmp_path / "snapshot.json"
        snapshot.write_text(
            json.dumps({"schema_version": "1", "advisories": {}}),
            encoding="utf-8",
        )
        graph = build_full_graph(
            gateway=stub,
            git_port=SubprocessGitPort(),
            lens_specs=LENS_SPECS,
            manifest_parsers=default_registry(),
            advisory=OfflineSnapshotAdvisory(snapshot),
            renderers={RenderFormat.JSON: JsonRenderer()},
            output_dir=tmp_path,
        )

        result = graph.invoke(
            {"repo": str(repo), "base": sha, "head": sha},
        )

        report: ReviewReport = result["report"]
        assert isinstance(report, ReviewReport)
        # No lens sections because the empty diff short-circuits before
        # the planner is even reached (prepare_diff writes a stub report
        # with `lenses=[]`).
        assert report.lenses == []
        assert report.total_findings == 0
        assert report.overall_severity is Severity.INFO

        # The empty-diff warning surfaces in the report's `warnings[]`.
        assert any("empty diff" in w for w in report.warnings)

        # The stub was never called — no lens worker ran.
        assert stub.calls == []
