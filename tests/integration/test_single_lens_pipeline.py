"""End-to-end integration test for the single-lens LangGraph pipeline.

The graph is built with `BUGS_AND_DEFECTS_SPEC`, a `SubprocessGitPort` (real
git), and an in-memory stub `LLMGateway` that pops canned `LensOutput`
values off a queue — one per chunk. The test verifies:

  - the graph builds and compiles without errors;
  - the final `report` has exactly one `LensSection` for `bugs_and_defects`;
  - the section contains findings carrying the buggy line as `evidence`;
  - `overall_severity` is one of `HIGH`/`CRITICAL`;
  - `JsonRenderer` produces JSON that round-trips back to an equal
    `ReviewReport` via `TypeAdapter(ReviewReport).validate_json`.

The git repo is real (subprocess), the LLM is fully stubbed — no network
calls, no API keys required. CI-friendly.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import TypeAdapter

from git_diff_analyzer.application.graph import build_single_lens_graph
from git_diff_analyzer.application.lens_specs import BUGS_AND_DEFECTS_SPEC
from git_diff_analyzer.domain.entities.lens import LensOutput
from git_diff_analyzer.domain.entities.review_report import (
    Finding,
    LensSection,
    ModelUsage,
    ReviewReport,
    Severity,
)
from git_diff_analyzer.domain.ports.llm_gateway import (
    LLMGatewayError,
    LLMRateLimitError,
)
from git_diff_analyzer.infrastructure.git.subprocess_git_port import (
    SubprocessGitPort,
)
from git_diff_analyzer.infrastructure.renderers.json_renderer import JsonRenderer

pytestmark = pytest.mark.skipif(
    shutil.which("git") is None,
    reason="git not on PATH",
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def buggy_repo(tmp_path: Path) -> tuple[Path, str, str]:
    """Create a tmp git repo with a deliberate off-by-one + swallowed exception.

    Returns:
        `(repo_path, base_sha, head_sha)` so the test can diff between
        the two commits.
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

    # Initial commit: clean version of the file.
    initial = (
        "def sum_items(items):\n"
        "    total = 0\n"
        "    for i in range(len(items)):\n"
        "        total += items[i]\n"
        "    return total\n"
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

    # Second commit: introduce an off-by-one bug AND a swallowed exception.
    buggy = (
        "def sum_items(items):\n"
        "    total = 0\n"
        "    for i in range(len(items) + 1):\n"
        "        try:\n"
        "            total += items[i]\n"
        "        except Exception:\n"
        "            pass\n"
        "    return total\n"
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
# Stub LLM
# ---------------------------------------------------------------------------


class StubLLMGateway:
    """In-memory `LLMGateway` that pops canned `LensOutput` per chunk.

    The stub records every (system, user) call so tests can assert the
    lens prompt was passed verbatim. Errors are simulated by enqueuing
    `LLMGatewayError` or `LLMRateLimitError` instead of `LensOutput`.
    """

    def __init__(
        self,
        canned: list[LensOutput | Exception],
    ) -> None:
        """Initialize with a queue of canned responses (FIFO)."""
        self._canned = list(canned)
        self.calls: list[dict[str, object]] = []
        self.deployment: str = "stub-deployment"

    def complete(
        self,
        *,
        system: str,
        user: str,
        schema: type,
    ) -> tuple[LensOutput, ModelUsage]:
        """Pop the next canned response and return it with synthetic usage."""
        self.calls.append({"system": system, "user": user, "schema": schema})
        if not self._canned:
            raise LLMGatewayError("StubLLMGateway: no canned responses left")
        next_response = self._canned.pop(0)
        if isinstance(next_response, Exception):
            raise next_response
        # Validate against the requested schema defensively.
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
    title: str,
    severity: Severity,
    evidence: str,
    confidence: float = 0.9,
) -> Finding:
    """Helper to build a `Finding` with a deterministic id."""
    return Finding(
        id=uuid4().hex,
        lens="bugs_and_defects",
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


class TestSingleLensPipeline:
    """End-to-end graph run with the `bugs_and_defects` lens."""

    def test_graph_runs_and_assembles_report(
        self, buggy_repo: tuple[Path, str, str],
    ) -> None:
        repo, base, head = buggy_repo

        canned_output = LensOutput(
            summary="Detected off-by-one bug + swallowed exception.",
            findings=[
                _make_finding(
                    title="off-by-one in loop bound",
                    severity=Severity.HIGH,
                    evidence="for i in range(len(items) + 1):",
                    confidence=0.92,
                ),
                _make_finding(
                    title="swallowed exception",
                    severity=Severity.MEDIUM,
                    evidence="except Exception:\n            pass",
                    confidence=0.85,
                ),
            ],
        )
        # Two canned outputs: one per expected chunk (small file → 1 chunk
        # in practice; we provide 2 so the stub survives any chunking variation).
        stub = StubLLMGateway([canned_output, canned_output])

        graph = build_single_lens_graph(
            lens=BUGS_AND_DEFECTS_SPEC,
            gateway=stub,
            git_port=SubprocessGitPort(),
        )

        result = graph.invoke(
            {"repo": str(repo), "base": base, "head": head},
        )

        # ---- graph produced a populated report ------------------------
        assert "report" in result, "graph did not set state['report']"
        report: ReviewReport = result["report"]
        assert isinstance(report, ReviewReport)

        # ---- one lens section, named `bugs_and_defects` ---------------
        assert len(report.lenses) == 1
        section: LensSection = report.lenses[0]
        assert section.lens == "bugs_and_defects"
        assert section.skipped_reason is None

        # ---- at least one finding, with the buggy line as evidence ----
        assert len(section.findings) >= 1
        buggy_lines = [
            f for f in section.findings
            if f.evidence and "range(len(items) + 1)" in f.evidence
        ]
        assert len(buggy_lines) >= 1

        # ---- overall severity matches the highest finding --------------
        assert report.overall_severity in {Severity.HIGH, Severity.CRITICAL}
        assert report.total_findings == len(section.findings)

        # ---- at least one ModelUsage row was recorded -----------------
        assert len(report.model_usage) >= 1

    def test_json_roundtrip_lossless(
        self, buggy_repo: tuple[Path, str, str],
    ) -> None:
        repo, base, head = buggy_repo

        canned_output = LensOutput(
            summary="single finding",
            findings=[
                _make_finding(
                    title="off-by-one in loop bound",
                    severity=Severity.HIGH,
                    evidence="for i in range(len(items) + 1):",
                ),
            ],
        )
        stub = StubLLMGateway([canned_output])
        graph = build_single_lens_graph(
            lens=BUGS_AND_DEFECTS_SPEC,
            gateway=stub,
            git_port=SubprocessGitPort(),
        )

        result = graph.invoke({"repo": str(repo), "base": base, "head": head})
        original: ReviewReport = result["report"]

        # Render to JSON and re-parse.
        rendered = JsonRenderer().render(original)
        adapter = TypeAdapter(ReviewReport)
        reparsed = adapter.validate_json(rendered)

        # Lossless: every field compares equal.
        assert reparsed == original

        # The JSON payload is non-empty and parses cleanly via `json.loads`
        # too (so downstream consumers don't need Pydantic).
        import json
        parsed_dict = json.loads(rendered)
        assert parsed_dict["schema_version"] == "1.0.0"
        assert len(parsed_dict["lenses"]) == 1
        assert parsed_dict["lenses"][0]["lens"] == "bugs_and_defects"

    def test_empty_diff_yields_report_with_warning(self, tmp_path: Path) -> None:
        """An empty diff short-circuits with a warning + stub report."""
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
        (tmp_path / "a.txt").write_text("hi\n", encoding="utf-8")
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

        # Stub returns a canned output but should never be called when the
        # diff is empty (prepare_diff short-circuits before lens_node).
        stub = StubLLMGateway(
            [LensOutput(summary="should not be called", findings=[])],
        )
        graph = build_single_lens_graph(
            lens=BUGS_AND_DEFECTS_SPEC,
            gateway=stub,
            git_port=SubprocessGitPort(),
        )

        result = graph.invoke(
            {"repo": str(tmp_path), "base": sha, "head": sha},
        )

        report = result["report"]
        assert isinstance(report, ReviewReport)
        assert report.total_findings == 0
        assert report.overall_severity == Severity.INFO
        assert any("empty diff" in w for w in report.warnings)
        # The stub was never invoked.
        assert stub.calls == []


class TestLensNodeRateLimit:
    """The lens node retries `LLMRateLimitError` then skips the chunk."""

    def test_rate_limit_retries_then_skips(
        self, buggy_repo: tuple[Path, str, str],
    ) -> None:
        repo, base, head = buggy_repo

        # First call: 429. Second call: clean output. Stub the queue with
        # one rate-limit + one good response.
        good = LensOutput(
            summary="recovered after retry",
            findings=[
                _make_finding(
                    title="recovered finding",
                    severity=Severity.HIGH,
                    evidence="for i in range(len(items) + 1):",
                ),
            ],
        )
        stub = StubLLMGateway([LLMRateLimitError("429"), good])

        graph = build_single_lens_graph(
            lens=BUGS_AND_DEFECTS_SPEC,
            gateway=stub,
            git_port=SubprocessGitPort(),
        )

        result = graph.invoke({"repo": str(repo), "base": base, "head": head})
        report = result["report"]
        assert report.total_findings >= 1
        # The lens node recovered — no fatal warning expected.
        assert not any("retries exhausted" in w for w in report.warnings)

    def test_persistent_rate_limit_emits_warning_and_skips(
        self, buggy_repo: tuple[Path, str, str],
    ) -> None:
        repo, base, head = buggy_repo

        # Always 429 — the lens node should bail after MAX_LENS_RETRIES.
        stub = StubLLMGateway(
            [LLMRateLimitError("429"), LLMRateLimitError("429")],
        )

        graph = build_single_lens_graph(
            lens=BUGS_AND_DEFECTS_SPEC,
            gateway=stub,
            git_port=SubprocessGitPort(),
        )

        result = graph.invoke({"repo": str(repo), "base": base, "head": head})
        report = result["report"]
        # The warning surfaces in `report.warnings` (via the synthesize
        # node's union of state["warnings"]).
        assert any("rate-limit" in w for w in report.warnings)
        # The lens section is present but has no findings (chunk was skipped).
        assert report.total_findings == 0
