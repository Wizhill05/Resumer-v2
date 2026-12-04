"""Resumer: local-first, agent-first résumé engine, CLI, stdio MCP server, and Python SDK."""

__version__ = "0.1.0"

from resumer.cloud import CloudClient, CloudError, Credentials
from resumer.llm import LLMError, ModelSpec, generate_resume_byok, resolve_model_spec
from resumer.store import LocalStore, StoredProfile
from resumer.tools import TOOL_SPECS, TOOLS_BY_NAME, ToolContext, ToolError, call_tool
from resumer_core.session import DraftSession

__all__ = [
    "CloudClient",
    "CloudError",
    "Credentials",
    "DraftSession",
    "LLMError",
    "LocalStore",
    "ModelSpec",
    "StoredProfile",
    "TOOLS_BY_NAME",
    "TOOL_SPECS",
    "ToolContext",
    "ToolError",
    "__version__",
    "call_tool",
    "generate_resume_byok",
    "resolve_model_spec",
]
