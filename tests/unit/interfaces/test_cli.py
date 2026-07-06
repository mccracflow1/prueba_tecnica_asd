"""CLI tests for `git_diff_analyzer.interfaces.cli`.

Uses `typer.testing.CliRunner`. The Azure gateway is replaced with an
in-memory stub (via `monkeypatch`) so no network / API key is needed. The
git repo is real (a tmp repo built with `subprocess`) so the diff loader
and planner exercise the real path.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from uuid import uuid4

import pytest
from typer.testing import CliRunner

from git_diff_analyzer.domain.entities.lens import LensOutput
from git_diff_analyzer.domain.entities.review_report import (
    Finding,
    ModelUsage,
    Severity,
)
from git_diff_analyzer.domain.ports.report_renderer import RenderFormat
from git_diff_analyzer.infrastructure.llm.azure_openai_gateway import (
    AzureChatOpenAIGateway,
)
from git_diff_analyzer.interfaces import cli

pytestmark = pytest.mark.skipif(
    shutil.which("git") is None,
    reason="git not on PATH",
)

runner = CliRunner()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _run_git(args: list[str], cwd: Path) -> None:
    subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        check=True,
        capture_output=True,
        text=True,
    )


def _rev_parse(cwd: Path) -> str:
    return subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=str(cwd),
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _make_repo(root: Path) -> tuple[Path, str, str]:
    """Create a tmp git repo with a small Python change; return (repo, base, head)."""
    root.mkdir(parents=True, exist_ok=True)
    _run_git(["init", "--initial-branch=main"], root)
    _run_git(["config", "user.email", "test@example.com"], root)
    _run_git(["config", "user.name", "Test"], root)

    (root / "calculator.py").write_text(
        "def add(a, b):\n    return a + b\n",
        encoding="utf-8",
    )
    _run_git(["add", "-A"], root)
    _run_git(["commit", "-m", "v1"], root)
    base = _rev_parse(root)

    (root / "calculator.py").write_text(
        "def add(a, b):\n    return a + b\n\n\ndef divide(a, b):\n    return a / b\n",
        encoding="utf-8",
    )
    _run_git(["add", "-A"], root)
    _run_git(["commit", "-m", "v2"], root)
    head = _rev_parse(root)
    return root, base, head


def _empty_snapshot(root: Path) -> Path:
    path = root / "advisories.json"
    path.write_text(
        json.dumps({"schema_version": "1", "advisories": {}}),
        encoding="utf-8",
    )
    return path


class _StubGateway:
    """In-memory `LLMGateway` returning a fixed-severity finding per call."""

    deployment = "stub-deployment"

    def __init__(self, severity: Severity | None) -> None:
        self._severity = severity

    def complete(
        self, *, system: str, user: str, schema: type,
    ) -> tuple[LensOutput, ModelUsage]:
        findings: list[Finding] = []
        if self._severity is not None:
            findings = [
                Finding(
                    id=uuid4().hex,
                    lens="bugs_and_defects",
                    severity=self._severity,
                    title="stub finding",
                    description="stub description",
                    rationale="stub rationale",
                    confidence=0.9,
                )
            ]
        usage = ModelUsage(
            deployment=self.deployment,
            prompt_tokens=1,
            completion_tokens=1,
            latency_ms=1,
        )
        return LensOutput(summary="stub summary", findings=findings), usage


def _install_stub(monkeypatch: pytest.MonkeyPatch, severity: Severity | None) -> None:
    """Replace `AzureChatOpenAIGateway.from_env` with a stub-returning factory."""
    stub = _StubGateway(severity)
    monkeypatch.setattr(
        AzureChatOpenAIGateway,
        "from_env",
        classmethod(lambda _cls: stub),
    )


def _text(result: object) -> str:
    """Return combined stdout + stderr from a CliRunner result."""
    out = getattr(result, "output", "") or ""
    try:
        err = result.stderr or ""  # type: ignore[attr-defined]
    except (ValueError, AttributeError):
        err = ""
    return out + err


# ---------------------------------------------------------------------------
# analyze — exit codes + --fail-on gate
# ---------------------------------------------------------------------------


def test_analyze_high_finding_fail_on_high_exits_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, base, head = _make_repo(tmp_path / "repo")
    out = tmp_path / "out"
    snap = _empty_snapshot(tmp_path)
    _install_stub(monkeypatch, Severity.HIGH)

    result = runner.invoke(
        cli.app,
        [
            "analyze", "--repo", str(repo), "--base", base, "--head", head,
            "--format", "md", "--output", str(out),
            "--fail-on", "high", "--advisory-snapshot", str(snap),
        ],
    )

    assert result.exit_code == 1, _text(result)
    assert (out / "report.md").exists()


def test_analyze_no_high_finding_fail_on_high_exits_0(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, base, head = _make_repo(tmp_path / "repo")
    out = tmp_path / "out"
    snap = _empty_snapshot(tmp_path)
    _install_stub(monkeypatch, None)  # no findings

    result = runner.invoke(
        cli.app,
        [
            "analyze", "--repo", str(repo), "--base", base, "--head", head,
            "--format", "md", "--output", str(out),
            "--fail-on", "high", "--advisory-snapshot", str(snap),
        ],
    )

    assert result.exit_code == 0, _text(result)
    assert (out / "report.md").exists()


def test_analyze_fail_on_medium_all_low_exits_0(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, base, head = _make_repo(tmp_path / "repo")
    out = tmp_path / "out"
    snap = _empty_snapshot(tmp_path)
    _install_stub(monkeypatch, Severity.LOW)

    result = runner.invoke(
        cli.app,
        [
            "analyze", "--repo", str(repo), "--base", base, "--head", head,
            "--format", "json", "--output", str(out),
            "--fail-on", "medium", "--advisory-snapshot", str(snap),
        ],
    )

    assert result.exit_code == 0, _text(result)


def test_analyze_format_all_writes_three_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, base, head = _make_repo(tmp_path / "repo")
    out = tmp_path / "out"
    snap = _empty_snapshot(tmp_path)
    _install_stub(monkeypatch, Severity.MEDIUM)

    result = runner.invoke(
        cli.app,
        [
            "analyze", "--repo", str(repo), "--base", base, "--head", head,
            "--format", "all", "--output", str(out),
            "--advisory-snapshot", str(snap),
        ],
    )

    assert result.exit_code == 0, _text(result)
    assert (out / "report.md").exists()
    assert (out / "results.sarif").exists()
    assert (out / "report.json").exists()


def test_analyze_non_git_repo_exits_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    not_a_repo = tmp_path / "plain"
    not_a_repo.mkdir()
    _install_stub(monkeypatch, None)

    result = runner.invoke(
        cli.app,
        ["analyze", "--repo", str(not_a_repo), "--base", "a", "--head", "b"],
    )

    assert result.exit_code == 2, _text(result)
    assert "not a git" in _text(result).lower()


def test_analyze_missing_env_exits_2_with_actionable_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, base, head = _make_repo(tmp_path / "repo")
    # Ensure the required Azure vars are absent so the real from_env raises.
    for var in (
        "AZURE_OPENAI_API_KEY",
        "AZURE_OPENAI_ENDPOINT",
        "AZURE_OPENAI_DEPLOYMENT_NAME",
    ):
        monkeypatch.delenv(var, raising=False)

    result = runner.invoke(
        cli.app,
        ["analyze", "--repo", str(repo), "--base", base, "--head", head],
    )

    text = _text(result)
    assert result.exit_code == 2, text
    assert "AZURE_OPENAI_API_KEY" in text
    assert "init" in text


def test_analyze_all_renderers_fail_exits_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, base, head = _make_repo(tmp_path / "repo")
    out = tmp_path / "out"
    snap = _empty_snapshot(tmp_path)
    _install_stub(monkeypatch, Severity.LOW)

    class _FailingRenderer:
        def __init__(self, fmt: RenderFormat) -> None:
            self.format = fmt

        def render(self, report: object) -> str:
            raise RuntimeError("boom")

        def write(self, report: object, path: Path) -> None:
            raise RuntimeError("boom")

    def _all_failing(_fmt: cli.FormatChoice) -> dict[RenderFormat, object]:
        return {
            RenderFormat.JSON: _FailingRenderer(RenderFormat.JSON),
            RenderFormat.MARKDOWN: _FailingRenderer(RenderFormat.MARKDOWN),
        }

    monkeypatch.setattr(cli, "_build_renderers", _all_failing)

    result = runner.invoke(
        cli.app,
        [
            "analyze", "--repo", str(repo), "--base", base, "--head", head,
            "--format", "all", "--output", str(out),
            "--advisory-snapshot", str(snap),
        ],
    )

    assert result.exit_code == 2, _text(result)
    assert "all renderers failed" in _text(result).lower()


# ---------------------------------------------------------------------------
# init
# ---------------------------------------------------------------------------


def test_init_writes_env_example_to_gitda_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GITDA_HOME", str(tmp_path))

    result = runner.invoke(cli.app, ["init"])

    assert result.exit_code == 0, _text(result)
    target = tmp_path / ".env.example"
    assert target.exists()
    body = target.read_text(encoding="utf-8")
    for var in (
        "AZURE_OPENAI_API_KEY",
        "AZURE_OPENAI_ENDPOINT",
        "AZURE_OPENAI_DEPLOYMENT_NAME",
        "OPENAI_API_VERSION",
    ):
        assert var in body


def test_init_preserves_existing_without_force(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GITDA_HOME", str(tmp_path))
    target = tmp_path / ".env.example"
    target.write_text("CUSTOM=keepme\n", encoding="utf-8")

    result = runner.invoke(cli.app, ["init"])

    assert result.exit_code == 0, _text(result)
    assert target.read_text(encoding="utf-8") == "CUSTOM=keepme\n"


def test_init_force_overwrites_existing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GITDA_HOME", str(tmp_path))
    target = tmp_path / ".env.example"
    target.write_text("CUSTOM=keepme\n", encoding="utf-8")

    result = runner.invoke(cli.app, ["init", "--force"])

    assert result.exit_code == 0, _text(result)
    assert "AZURE_OPENAI_API_KEY" in target.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# version
# ---------------------------------------------------------------------------


def test_version_prints_version_string() -> None:
    from git_diff_analyzer import __version__

    result = runner.invoke(cli.app, ["version"])

    assert result.exit_code == 0, _text(result)
    assert __version__ in _text(result)
