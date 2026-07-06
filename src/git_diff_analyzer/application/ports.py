"""Application-layer ports (future home for cross-domain protocol interfaces).

PR-3 has no application-level ports yet — the only ports so far live in
`domain/ports/` (`GitPort`, `LLMGateway`, `ReportRenderer`). This module
exists as a placeholder so that the import-linter contract
`no-llm-in-domain` can already enforce that no future port under
`git_diff_analyzer.application.ports` imports from `langchain*` /
`langgraph*` / `openai`.

When the planner / multi-lens orchestration grows its own port interfaces
(PR-4+), they should be defined in this module (or its submodules) and
still respect the hex contract.
"""
from __future__ import annotations

__all__: list[str] = []
