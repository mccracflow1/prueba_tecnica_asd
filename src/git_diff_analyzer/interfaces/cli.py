"""git-diff-analyzer CLI (typer).

Usage:
    git-diff-analyzer analyze --repo PATH --base REF --head REF \
        [--format {md,sarif,json,all}] [--output DIR] [--fail-on LEVEL]
    git-diff-analyzer init [--force]
    git-diff-analyzer version

Exit codes:
    0 = success (at least one renderer succeeded; --fail-on threshold not exceeded)
    1 = --fail-on threshold exceeded (renderers succeeded)
    2 = unrecoverable failure (all renderers failed, missing env, non-git repo, etc.)

Output streams: `analyze` writes ALL progress + status to stderr so stdout
stays empty (the report is written to files under `--output`). Only
`version` writes to stdout. This matches the `cli-interface` spec's
"Logging and Output Streams" requirement.
"""
from __future__ import annotations

import os
from enum import StrEnum
from pathlib import Path

import typer

from git_diff_analyzer.application.graph.graph_builder import build_full_graph
from git_diff_analyzer.application.graph.state import AgentState
from git_diff_analyzer.application.lens_specs import LENS_SPECS
from git_diff_analyzer.domain.entities.review_report import ReviewReport, Severity
from git_diff_analyzer.domain.ports.llm_gateway import LLMGatewayError
from git_diff_analyzer.domain.ports.report_renderer import (
    CANONICAL_FILENAME,
    RenderFormat,
    ReportRenderer,
)
from git_diff_analyzer.infrastructure.advisories.offline_snapshot import (
    OfflineSnapshotAdvisory,
)
from git_diff_analyzer.infrastructure.advisories.osv_dev import OsvDevAdvisory
from git_diff_analyzer.infrastructure.git.subprocess_git_port import SubprocessGitPort
from git_diff_analyzer.infrastructure.llm.azure_openai_gateway import (
    AzureChatOpenAIGateway,
)
from git_diff_analyzer.infrastructure.manifests import default_registry
from git_diff_analyzer.infrastructure.renderers.json_renderer import JsonRenderer
from git_diff_analyzer.infrastructure.renderers.markdown_renderer import MarkdownRenderer
from git_diff_analyzer.infrastructure.renderers.sarif_renderer import SarifRenderer

app = typer.Typer(
    name="git-diff-analyzer",
    help="Multi-agent git diff reviewer (LangChain + Azure OpenAI).",
    no_args_is_help=True,
    add_completion=False,
)

# Severity rank for the `--fail-on` gate. Higher = more severe.
_SEVERITY_RANK: dict[Severity, int] = {
    Severity.INFO: 0,
    Severity.LOW: 1,
    Severity.MEDIUM: 2,
    Severity.HIGH: 3,
    Severity.CRITICAL: 4,
}

# Contents written by `init` — placeholder values for every runtime env var.
_ENV_EXAMPLE_BODY = (
    "# Azure OpenAI - required for `analyze`\n"
    "AZURE_OPENAI_API_KEY=\n"
    "AZURE_OPENAI_ENDPOINT=\n"
    "AZURE_OPENAI_DEPLOYMENT_NAME=\n"
    "OPENAI_API_VERSION=2025-04-01-preview\n"
    "\n"
    "# Set to 1 to run end-to-end tests against a real Azure deployment.\n"
    "# Leave at 0 in CI / sandboxed environments.\n"
    "GITDA_RUN_E2E=0\n"
)


class FormatChoice(StrEnum):
    """`--format` choices."""

    MD = "md"
    SARIF = "sarif"
    JSON = "json"
    ALL = "all"


class FailOnLevel(StrEnum):
    """`--fail-on` threshold levels (ordered none < info < ... < critical)."""

    NONE = "none"
    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


def _err(message: str) -> None:
    """Write `message` to stderr (plain text, no ANSI)."""
    typer.echo(message, err=True)


def _build_renderers(fmt: FormatChoice) -> dict[RenderFormat, ReportRenderer]:
    """Return the renderer set selected by `fmt`.

    Args:
        fmt: The `--format` choice.

    Returns:
        A mapping of `RenderFormat` to a fresh renderer instance. `all`
        returns every renderer; a single choice returns just that one.
    """
    renderers: dict[RenderFormat, ReportRenderer] = {}
    if fmt in (FormatChoice.MD, FormatChoice.ALL):
        renderers[RenderFormat.MARKDOWN] = MarkdownRenderer()
    if fmt in (FormatChoice.SARIF, FormatChoice.ALL):
        renderers[RenderFormat.SARIF] = SarifRenderer()
    if fmt in (FormatChoice.JSON, FormatChoice.ALL):
        renderers[RenderFormat.JSON] = JsonRenderer()
    return renderers


def _resolve_advisory(
    snapshot: Path | None,
) -> OsvDevAdvisory | OfflineSnapshotAdvisory:
    """Return the advisory adapter — offline snapshot when given, else live.

    Args:
        snapshot: Optional path to an offline advisory snapshot JSON.

    Returns:
        `OfflineSnapshotAdvisory` when `snapshot` is provided, otherwise the
        live `OsvDevAdvisory`.
    """
    if snapshot is not None:
        return OfflineSnapshotAdvisory(snapshot)
    return OsvDevAdvisory()


def _compute_overall_severity(report: ReviewReport) -> Severity:
    """Return the worst severity across findings and library advisories.

    Library entries carrying advisory ids are treated as at least HIGH so a
    vulnerable dependency trips a `--fail-on high` gate even if no LLM lens
    emitted a finding.

    Args:
        report: The assembled review report.

    Returns:
        The most severe `Severity` observed (INFO when nothing was found).
    """
    worst = Severity.INFO
    for section in report.lenses:
        for finding in section.findings:
            if _SEVERITY_RANK[finding.severity] > _SEVERITY_RANK[worst]:
                worst = finding.severity
    for library in report.libraries:
        if library.advisory_ids and _SEVERITY_RANK[Severity.HIGH] > _SEVERITY_RANK[worst]:
            worst = Severity.HIGH
    return worst


@app.command()
def analyze(
    repo: Path = typer.Option(
        Path("."), "--repo", "-r", help="Path to the git repo on disk.",
    ),
    base: str = typer.Option(
        ..., "--base", "-b", help="Base ref (SHA, branch, or tag).",
    ),
    head: str = typer.Option(
        ..., "--head", help="Head ref (SHA, branch, or tag).",
    ),
    fmt: FormatChoice = typer.Option(
        FormatChoice.ALL, "--format", "-f", help="Output format(s).",
    ),
    output: Path = typer.Option(
        Path("./out"), "--output", "-o", help="Output directory.",
    ),
    fail_on: FailOnLevel | None = typer.Option(
        None, "--fail-on", help="Exit 1 if max severity >= this level.",
    ),
    snapshot: Path | None = typer.Option(
        None,
        "--advisory-snapshot",
        help="Path to an offline advisory snapshot JSON. If omitted, live osv.dev is used.",
    ),
    max_concurrency: int = typer.Option(
        4, "--max-concurrency", help="Parallel lens cap.",
    ),
) -> None:
    """Run the multi-agent review over the diff between two refs."""
    # 1. Validate repo + build the gateway (env-only credentials).
    if not (repo / ".git").exists():
        _err(f"error: not a git repository (no .git): {repo}")
        raise typer.Exit(code=2)
    try:
        gateway = AzureChatOpenAIGateway.from_env()
    except (LLMGatewayError, ValueError) as exc:
        _err(f"error: {exc}")
        _err("hint: run `git-diff-analyzer init` to scaffold a .env.example")
        raise typer.Exit(code=2) from exc

    # 2. Build the adapters + renderers.
    renderers = _build_renderers(fmt)
    graph = build_full_graph(
        gateway=gateway,
        git_port=SubprocessGitPort(),
        lens_specs=LENS_SPECS,
        manifest_parsers=default_registry(),
        advisory=_resolve_advisory(snapshot),
        renderers=renderers,
        output_dir=output,
    )

    # 3. Invoke the graph.
    init_state: AgentState = {
        "repo": str(repo.resolve()),
        "base": base,
        "head": head,
    }
    try:
        result = graph.invoke(
            init_state, config={"max_concurrency": max_concurrency},
        )
    except Exception as exc:
        _err(f"error: pipeline failed: {exc}")
        raise typer.Exit(code=2) from exc

    report = result.get("report")
    if report is None:
        _err("error: pipeline produced no report")
        raise typer.Exit(code=2)

    # 4. Exit code: 2 only when EVERY renderer failed.
    render_failures = set(result.get("render_failures") or [])
    succeeded = [fmt_ for fmt_ in renderers if fmt_.value not in render_failures]
    if renderers and not succeeded:
        _err("error: all renderers failed")
        for failure in render_failures:
            _err(f"  {failure} render failed")
        raise typer.Exit(code=2)

    worst = _compute_overall_severity(report)
    _err(
        f"ok: review complete - {report.total_findings} findings, "
        f"overall severity = {worst.value}",
    )
    for warning in report.warnings:
        _err(f"  warn: {warning}")
    for failure in render_failures:
        _err(f"  warn: {failure} render failed")
    for fmt_ in succeeded:
        _err(f"  output: {output / CANONICAL_FILENAME[fmt_]}")

    # 5. `--fail-on` gate.
    if fail_on is not None and fail_on is not FailOnLevel.NONE:
        threshold = _SEVERITY_RANK[Severity(fail_on.value)]
        if _SEVERITY_RANK[worst] >= threshold:
            _err(f"fail: severity {worst.value} >= {fail_on.value}; exiting 1")
            raise typer.Exit(code=1)

    raise typer.Exit(code=0)


@app.command()
def init(
    force: bool = typer.Option(
        False, "--force", help="Overwrite an existing .env.example.",
    ),
) -> None:
    """Write a `.env.example` to the current directory (or `GITDA_HOME`)."""
    target = Path(os.environ.get("GITDA_HOME", ".")) / ".env.example"
    if target.exists() and not force:
        _err(f"{target} already exists; pass --force to overwrite.")
        raise typer.Exit(code=0)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(_ENV_EXAMPLE_BODY, encoding="utf-8")
    typer.echo(f"ok: wrote {target}")


@app.command()
def version() -> None:
    """Print the package version + key dependency versions + Azure deployment."""
    from importlib.metadata import PackageNotFoundError
    from importlib.metadata import version as _pkg_version

    from git_diff_analyzer import __version__

    typer.echo(f"git-diff-analyzer {__version__}")
    for package in ("langchain", "langgraph"):
        try:
            typer.echo(f"{package} {_pkg_version(package)}")
        except PackageNotFoundError:
            typer.echo(f"{package} (not installed)")
    deployment = os.getenv("AZURE_OPENAI_DEPLOYMENT_NAME") or "(unset)"
    typer.echo(f"azure deployment: {deployment}")


def main() -> None:
    """Console-script entry point (`git-diff-analyzer`)."""
    app()


if __name__ == "__main__":
    main()
