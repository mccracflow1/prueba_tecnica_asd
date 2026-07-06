"""Integration test for the multi-lens parallel fan-out.

Builds `build_full_graph` against `LENS_SPECS` (the 6 code lenses
registered in PR-4) using a per-lens stub `LLMGateway` that detects the
calling lens by sniffing the system prompt's opener. Each lens worker
runs in parallel (one Pregel superstep), the `operator.add` reducer
collapses per-node sections into `state["lens_sections"]`, and the
synthesize node emits one `LensSection` per planned lens — regardless
of whether the lens worker produced findings or not.

The git repo is real (subprocess), the LLM is fully stubbed — no network
calls, no API keys required. CI-friendly.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from uuid import uuid4

import pytest

from git_diff_analyzer.application.graph import build_full_graph
from git_diff_analyzer.application.lens_specs import LENS_SPECS
from git_diff_analyzer.application.planner import DiffSize
from git_diff_analyzer.domain.entities.lens import LensName, LensOutput
from git_diff_analyzer.domain.entities.review_report import (
    Finding,
    LensSection,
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


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def small_python_repo(tmp_path: Path) -> tuple[Path, str, str]:
    """Create a tmp git repo with a ~50-line Python file change.

    Returns:
        `(repo_path, base_sha, head_sha)` so the test can diff between the
        two commits.
    """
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

    # Initial commit: clean version.
    initial = (
        "def sum_items(items):\n"
        "    total = 0\n"
        "    for i in range(len(items)):\n"
        "        total += items[i]\n"
        "    return total\n"
        "\n"
        "\n"
        "def safe_divide(a, b):\n"
        "    return a / b\n"
        "\n"
        "\n"
        "def lookup(d, key):\n"
        "    return d[key]\n"
    )
    (tmp_path / "calculator.py").write_text(initial, encoding="utf-8")
    subprocess.run(
        ["git", "add", "-A"],
        cwd=str(tmp_path),
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["git", "commit", "-m", "v1 clean"],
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

    # Second commit: introduce an off-by-one + a swallowed exception. ~10
    # net changed lines → falls comfortably in the SMALL tier (≤100 lines).
    buggy = (
        "def sum_items(items):\n"
        "    total = 0\n"
        "    for i in range(len(items) + 1):\n"
        "        try:\n"
        "            total += items[i]\n"
        "        except Exception:\n"
        "            pass\n"
        "    return total\n"
        "\n"
        "\n"
        "def safe_divide(a, b):\n"
        "    if b == 0:\n"
        "        return None\n"
        "    return a / b\n"
        "\n"
        "\n"
        "def lookup(d, key, default=None):\n"
        "    if key not in d:\n"
        "        return default\n"
        "    return d[key]\n"
    )
    (tmp_path / "calculator.py").write_text(buggy, encoding="utf-8")
    subprocess.run(
        ["git", "add", "-A"],
        cwd=str(tmp_path),
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["git", "commit", "-m", "v2 introduce off-by-one + swallowed exception"],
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


# ---------------------------------------------------------------------------
# Per-lens stub LLM
# ---------------------------------------------------------------------------


# Map each `LensName` to a unique prompt-opener substring used by the stub
# to detect which lens is asking. The substrings are stable because they
# come from the locked system prompts and we control the templates.
_LENS_PROMPT_SIGNATURE: dict[LensName, str] = {
    LensName.BEST_PRACTICES: "you are a meticulous code reviewer focused on "
    "language idioms",
    LensName.IMPROVEMENTS: "you are a senior staff engineer proposing concrete "
    "refactor",
    LensName.FEATURE_IDENTIFICATION: "you are a meticulous code reviewer "
    "identifying the new functionality",
    LensName.BUGS_AND_DEFECTS: "you are a meticulous code reviewer hunting for "
    "bugs and defects",
    LensName.MAINTAINABILITY_RISK: "you are a meticulous code reviewer measuring "
    "maintainability",
    LensName.FUTURE_PROBLEMS: "you are a senior staff engineer with a 6-month "
    "time horizon",
}


def _detect_lens(system: str) -> LensName:
    """Return the `LensName` whose signature appears in `system`."""
    system_lower = system.lower()
    for lens_name, signature in _LENS_PROMPT_SIGNATURE.items():
        if signature in system_lower:
            return lens_name
    raise AssertionError(
        f"PerLensStubGateway: cannot detect lens from system prompt opener: "
        f"{system[:120]!r}"
    )


class PerLensStubGateway:
    """In-memory `LLMGateway` that pops canned `LensOutput` per lens.

    Each lens has its own queue. The stub detects the calling lens by
    inspecting the system prompt's opener and dequeues the next canned
    response. When the queue is empty it pops a default empty response
    so chunked calls don't blow up.

    Attributes:
        calls: Recorded `(lens_name, system, user, schema)` per call.
        deployment: Deployment name baked into `ModelUsage`.
    """

    def __init__(
        self,
        canned: dict[LensName, list[LensOutput]],
    ) -> None:
        """Initialize with a queue of canned responses per lens (FIFO)."""
        self._canned: dict[LensName, list[LensOutput]] = {
            lens: list(outputs) for lens, outputs in canned.items()
        }
        self.calls: list[dict[str, object]] = []
        self.deployment: str = "stub-deployment"

    def complete(
        self,
        *,
        system: str,
        user: str,
        schema: type,
    ) -> tuple[LensOutput, ModelUsage]:
        """Pop the next canned response for the detected lens."""
        lens = _detect_lens(system)
        self.calls.append(
            {"lens": lens, "system": system, "user": user, "schema": schema},
        )
        queue = self._canned.setdefault(lens, [])
        # Default empty response — keeps the lens node happy even when
        # the test enqueues fewer responses than chunks.
        next_response = (
            queue.pop(0) if queue else LensOutput(summary="", findings=[])
        )

        if not isinstance(next_response, LensOutput):
            next_response = LensOutput.model_validate(next_response)

        usage = ModelUsage(
            deployment=self.deployment,
            prompt_tokens=100,
            completion_tokens=50,
            latency_ms=10,
        )
        return next_response, usage


def _make_finding(
    *,
    lens: LensName,
    title: str,
    severity: Severity,
    evidence: str,
    confidence: float = 0.9,
) -> Finding:
    """Helper to build a `Finding` with a deterministic id."""
    return Finding(
        id=uuid4().hex,
        lens=lens.value,
        severity=severity,
        title=title,
        description=f"description for {title}",
        rationale="rationale",
        confidence=confidence,
        evidence=evidence,
        suggested_fix=f"patch hint for {title}",
    )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestParallelFanout:
    """End-to-end run of `build_full_graph` with 6 parallel lenses."""

    def test_full_graph_runs_all_six_lenses_in_parallel(
        self,
        small_python_repo: tuple[Path, str, str],
        tmp_path: Path,
    ) -> None:
        repo, base, head = small_python_repo

        # Per-lens canned outputs. Each lens emits one finding — enough to
        # assert the fan-out reaches every lens node without bloating the
        # test fixture.
        canned: dict[LensName, list[LensOutput]] = {
            LensName.BEST_PRACTICES: [
                LensOutput(
                    summary="naming convention drift",
                    findings=[
                        _make_finding(
                            lens=LensName.BEST_PRACTICES,
                            title="use snake_case for local vars",
                            severity=Severity.LOW,
                            evidence="except Exception:",
                            confidence=0.7,
                        ),
                    ],
                ),
            ],
            LensName.IMPROVEMENTS: [
                LensOutput(
                    summary="extract safe indexing helper",
                    findings=[
                        _make_finding(
                            lens=LensName.IMPROVEMENTS,
                            title="replace try/except with explicit bound check",
                            severity=Severity.MEDIUM,
                            evidence="for i in range(len(items) + 1):",
                            confidence=0.85,
                        ),
                    ],
                ),
            ],
            LensName.FEATURE_IDENTIFICATION: [
                LensOutput(
                    summary="adds None guard to safe_divide",
                    findings=[
                        _make_finding(
                            lens=LensName.FEATURE_IDENTIFICATION,
                            title="safe_divide gains zero-guard",
                            severity=Severity.INFO,
                            evidence="if b == 0:",
                            confidence=0.9,
                        ),
                    ],
                ),
            ],
            LensName.BUGS_AND_DEFECTS: [
                LensOutput(
                    summary="off-by-one + swallowed exception",
                    findings=[
                        _make_finding(
                            lens=LensName.BUGS_AND_DEFECTS,
                            title="off-by-one in loop bound",
                            severity=Severity.HIGH,
                            evidence="for i in range(len(items) + 1):",
                            confidence=0.92,
                        ),
                        _make_finding(
                            lens=LensName.BUGS_AND_DEFECTS,
                            title="swallowed exception",
                            severity=Severity.MEDIUM,
                            evidence="except Exception:\n            pass",
                            confidence=0.85,
                        ),
                    ],
                ),
            ],
            LensName.MAINTAINABILITY_RISK: [
                LensOutput(
                    summary="deep nesting in sum_items",
                    findings=[
                        _make_finding(
                            lens=LensName.MAINTAINABILITY_RISK,
                            title="nested try inside loop",
                            severity=Severity.MEDIUM,
                            evidence="for i in range(len(items) + 1):\n        try:",
                            confidence=0.8,
                        ),
                    ],
                ),
            ],
            LensName.FUTURE_PROBLEMS: [
                LensOutput(
                    summary="swallowed exception will mask future IndexErrors",
                    findings=[
                        _make_finding(
                            lens=LensName.FUTURE_PROBLEMS,
                            title="silent error swallowing hides future bugs",
                            severity=Severity.LOW,
                            evidence="except Exception:\n            pass",
                            confidence=0.6,
                        ),
                    ],
                ),
            ],
        }
        stub = PerLensStubGateway(canned)

        # PR-5: build_full_graph now requires manifest_parsers + advisory.
        # The test diff has no manifest changes, so an empty snapshot
        # adapter is sufficient (the library_audit node produces an
        # empty section with a skipped_reason).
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
            {"repo": str(repo), "base": base, "head": head},
        )

        # ---- graph produced a populated report ------------------------
        assert "report" in result, "graph did not set state['report']"
        report: ReviewReport = result["report"]
        assert isinstance(report, ReviewReport)

        # ---- planner chose the SMALL tier ------------------------------
        assert "plan" in result
        assert result["plan"].size is DiffSize.SMALL
        assert result["plan"].parallel is True
        assert len(result["plan"].lenses) == 6

        # ---- six sections, one per planned lens + library_audit ---------
        # PR-5: the always-on `library_audit` lens adds one more section,
        # so the report has 7 sections total: 6 LLM lenses + 1 audit.
        assert len(report.lenses) == 7
        lens_names = {section.lens for section in report.lenses}
        expected_lens_names = {name.value for name in LENS_SPECS}
        assert lens_names == expected_lens_names

        # ---- `total_findings` matches the per-section sum --------------
        assert report.total_findings == sum(
            len(section.findings) for section in report.lenses
        )

        # ---- every lens name from `LENS_SPECS` produced a section ------
        for spec_name in LENS_SPECS:
            section: LensSection = next(
                s for s in report.lenses if s.lens == spec_name.value
            )
            assert section is not None

        # ---- at least one bugs_and_defects finding with high confidence -
        bugs_section = next(
            s for s in report.lenses if s.lens == LensName.BUGS_AND_DEFECTS.value
        )
        confident_bugs = [
            f for f in bugs_section.findings if f.confidence > 0.5
        ]
        assert len(confident_bugs) >= 1

        # ---- stub was hit at least once per LLM lens --------------------
        # PR-5: the library_audit lens is non-LLM and runs in its own
        # node, so the stub gateway is only invoked for the six LLM
        # lenses (library_audit does NOT call the LLM gateway).
        called_lenses = {call["lens"] for call in stub.calls}
        assert called_lenses == {
            LensName.BEST_PRACTICES,
            LensName.IMPROVEMENTS,
            LensName.FEATURE_IDENTIFICATION,
            LensName.BUGS_AND_DEFECTS,
            LensName.MAINTAINABILITY_RISK,
            LensName.FUTURE_PROBLEMS,
        }

        # ---- `lens_sections` reducer merged every parallel write ------
        # PR-5: 7 sections (6 LLM lenses + library_audit) are written.
        assert "lens_sections" in result
        assert len(result["lens_sections"]) == 7

    def test_full_graph_handles_zero_findings_from_every_lens(
        self,
        small_python_repo: tuple[Path, str, str],
        tmp_path: Path,
    ) -> None:
        repo, base, head = small_python_repo

        # Empty canned queues → every lens returns `summary=""`, `findings=[]`.
        stub = PerLensStubGateway({})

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
            {"repo": str(repo), "base": base, "head": head},
        )
        report: ReviewReport = result["report"]
        assert report.total_findings == 0
        # 7 sections: 6 LLM lenses + library_version_audit (PR-5).
        assert len(report.lenses) == 7
        for section in report.lenses:
            assert section.findings == []
        assert report.overall_severity is Severity.INFO
