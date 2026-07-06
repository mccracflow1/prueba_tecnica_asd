"""LLM gateway adapters (Azure OpenAI via langchain-openai).

The only LLM provider for v1 is Azure OpenAI; PR-3 ships just the
`AzureChatOpenAIGateway`. New adapters (e.g. an OpenAI-direct fallback)
can be added here without touching `domain/ports/llm_gateway.py`.
"""
from git_diff_analyzer.infrastructure.llm.azure_openai_gateway import (
    DEFAULT_API_VERSION,
    AzureChatOpenAIGateway,
)

__all__ = ["DEFAULT_API_VERSION", "AzureChatOpenAIGateway"]
