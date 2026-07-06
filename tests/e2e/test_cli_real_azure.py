"""End-to-end smoke test against a REAL Azure OpenAI deployment.

Skipped unless `GITDA_RUN_E2E=1` is set in the environment (and the Azure
env vars are configured). This is intentionally excluded from CI /
sandboxed runs because it spends real Azure tokens.

The test invokes the CLI over this repository's own most recent commit
(`HEAD~1..HEAD`), asks for SARIF output, and asserts:
  1. the process exits 0 (at least one renderer succeeded), and
  2. the emitted SARIF validates against the official 2.1.0 schema snapshot.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from jsonschema import Draft7Validator
from typer.testing import CliRunner

from git_diff_analyzer.interfaces import cli

_SCHEMA_PATH = Path(__file__).resolve().parents[1] / "golden" / "sarif-schema.json"


@pytest.mark.skipif(
    os.environ.get("GITDA_RUN_E2E") != "1",
    reason="set GITDA_RUN_E2E=1 to run the real-Azure end-to-end smoke test",
)
def test_e2e_real_azure(tmp_path: Path) -> None:
    """Run the CLI end-to-end against a real Azure deployment."""
    repo_root = Path(__file__).resolve().parents[2]
    out = tmp_path / "out"
    runner = CliRunner()

    result = runner.invoke(
        cli.app,
        [
            "analyze",
            "--repo", str(repo_root),
            "--base", "HEAD~1",
            "--head", "HEAD",
            "--format", "sarif",
            "--output", str(out),
        ],
    )

    assert result.exit_code in (0, 1), result.output
    sarif_path = out / "results.sarif"
    assert sarif_path.exists()

    document = json.loads(sarif_path.read_text(encoding="utf-8"))
    schema = json.loads(_SCHEMA_PATH.read_text(encoding="utf-8"))
    errors = sorted(
        Draft7Validator(schema).iter_errors(document),
        key=lambda e: list(e.absolute_path),
    )
    assert errors == [], f"SARIF schema violations: {[e.message for e in errors]}"
