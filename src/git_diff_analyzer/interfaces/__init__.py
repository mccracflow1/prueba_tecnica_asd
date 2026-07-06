"""Entry points: typer CLI."""

from git_diff_analyzer.interfaces.cli import analyze, app, init, main, version

__all__ = ["analyze", "app", "init", "main", "version"]
