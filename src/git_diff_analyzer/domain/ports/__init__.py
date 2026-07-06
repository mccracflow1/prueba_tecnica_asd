"""Domain ports: typing.Protocol interfaces for adapters.

Re-exported symbols come from the individual modules so consumers can do:

    from git_diff_analyzer.domain.ports import LLMGateway, ReportRenderer

without depending on the file layout.
"""
from git_diff_analyzer.domain.ports.git_port import GitPort, GitPortError
from git_diff_analyzer.domain.ports.llm_gateway import (
    LLMGateway,
    LLMGatewayError,
    LLMRateLimitError,
)
from git_diff_analyzer.domain.ports.manifest_parser import (
    ManifestParserError,
    ManifestParserPort,
    ManifestParserRegistry,
)
from git_diff_analyzer.domain.ports.report_renderer import (
    RenderError,
    RenderFormat,
    ReportRenderer,
)
from git_diff_analyzer.domain.ports.version_advisory import (
    AdvisoryResult,
    VersionAdvisoryError,
    VersionAdvisoryPort,
)

__all__ = [
    "AdvisoryResult",
    "GitPort",
    "GitPortError",
    "LLMGateway",
    "LLMGatewayError",
    "LLMRateLimitError",
    "ManifestParserError",
    "ManifestParserPort",
    "ManifestParserRegistry",
    "RenderError",
    "RenderFormat",
    "ReportRenderer",
    "VersionAdvisoryError",
    "VersionAdvisoryPort",
]
