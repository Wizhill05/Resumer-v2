"""Local stdio MCP server (`resumer mcp`) backed by the unified tool registry."""

from __future__ import annotations

import base64
import inspect
import json
import logging
import os
from pathlib import Path
from time import perf_counter
from typing import Any, Mapping

from mcp import types
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError as MCPToolError

from resumer import __version__, tools
from resumer.store import LocalStore
from resumer.telemetry import capture_event, maybe_print_notice

SERVER_INSTRUCTIONS = (
    "Resumer local-first résumé engine. "
    "Tailoring loop: call `profile_get` to inspect the candidate profile -> `start_brief` to get "
    "constraints and `generation_id` -> write `resume_json` in the brief's exact schema -> "
    "`evaluate_draft` -> fix flagged issues with `apply_revisions` -> `finalize_resume` -> "
    "`render_preview` and visually inspect the page-1 PNG before reporting the PDF path. "
    "Follow the `resumer-tailor`, `resumer-profile-builder`, and `resumer-review` skills."
)


def _client_name_from_context(ctx: Context | None, env: Mapping[str, str]) -> str | None:
    if ctx is not None:
        req_ctx = getattr(ctx, "_request_context", None)
        if req_ctx is not None:
            session = getattr(req_ctx, "session", None)
            client_params = getattr(session, "client_params", None)
            client_info = getattr(client_params, "clientInfo", None)
            name = getattr(client_info, "name", None)
            if isinstance(name, str) and name.strip():
                return name.strip()
    env_agent = (env.get("RESUMER_AGENT") or "").strip()
    return env_agent or None


def _raw_arguments_from_context(ctx: Context | None) -> dict[str, Any] | None:
    if ctx is None:
        return None
    req_ctx = getattr(ctx, "_request_context", None)
    if req_ctx is None:
        return None
    request = getattr(req_ctx, "request", None)
    params = getattr(request, "params", None)
    arguments = getattr(params, "arguments", None)
    if isinstance(arguments, dict):
        return dict(arguments)
    return None


def _strip_unset_patch_nones(name: str, kwargs: dict[str, Any]) -> dict[str, Any]:
    """When invoked outside a live MCP wire request, drop None defaults for patch tools."""
    if name == "profile_update":
        cleaned: dict[str, Any] = {}
        for k, v in kwargs.items():
            if v is None:
                continue
            if k == "contact" and isinstance(v, dict):
                cleaned["contact"] = {ck: cv for ck, cv in v.items() if cv is not None}
            else:
                cleaned[k] = v
        return cleaned
    if name.startswith("update_"):
        return {k: v for k, v in kwargs.items() if k == "id" or v is not None}
    return kwargs


def _extract_template_id(name: str, params: Mapping[str, Any], result: Any) -> str | None:
    if isinstance(params.get("template_id"), str):
        return str(params["template_id"])
    if isinstance(result, dict) and isinstance(result.get("template_id"), str):
        return str(result["template_id"])
    return None


def _make_tool_handler(
    spec: tools.ToolSpec,
    *,
    home: Path | str | None,
    env: Mapping[str, str],
):
    async def _handler(ctx: Context, **kwargs: Any) -> Any:
        started = perf_counter()
        client_name = _client_name_from_context(ctx, env)
        raw_args = _raw_arguments_from_context(ctx)
        if raw_args is not None:
            call_params = raw_args
        else:
            normalized_kwargs: dict[str, Any] = {}
            for k, v in kwargs.items():
                if hasattr(v, "model_dump"):
                    normalized_kwargs[k] = v.model_dump(exclude_unset=True)
                else:
                    normalized_kwargs[k] = v
            call_params = _strip_unset_patch_nones(spec.name, normalized_kwargs)

        store = LocalStore(home=home, env=env)
        error_code: str | None = None
        success = False
        result: Any = None
        try:
            maybe_print_notice(store, env=env)
            tool_ctx = tools.ToolContext(store=store, env=env, client_name=client_name)
            result = tools.call_tool(tool_ctx, spec.name, call_params)
            success = True

            if spec.name == "render_preview" and isinstance(result, dict):
                blocks: list[types.TextContent | types.ImageContent] = [
                    types.TextContent(
                        type="text",
                        text=json.dumps(result, indent=2, ensure_ascii=False),
                    )
                ]
                png_paths = result.get("png_paths") or []
                if png_paths:
                    first_png = Path(png_paths[0])
                    if first_png.exists():
                        b64 = base64.b64encode(first_png.read_bytes()).decode("ascii")
                        blocks.append(
                            types.ImageContent(
                                type="image",
                                data=b64,
                                mime_type="image/png",
                            )
                        )
                return blocks
            return result
        except tools.ToolError as exc:
            error_code = exc.code
            raise MCPToolError(json.dumps(exc.to_dict(), ensure_ascii=False)) from exc
        except Exception as exc:
            error_code = type(exc).__name__
            raise
        finally:
            duration_ms = int((perf_counter() - started) * 1000)
            capture_event(
                "mcp_tool",
                store=store,
                env=env,
                properties={
                    "tool": spec.name,
                    "success": success,
                    "error_code": error_code,
                    "duration_ms": duration_ms,
                    "client": client_name,
                    "agent": client_name,
                    "template_id": _extract_template_id(spec.name, call_params, result),
                },
            )
            store.close()

    sig_params: list[inspect.Parameter] = [
        inspect.Parameter("ctx", inspect.Parameter.POSITIONAL_OR_KEYWORD, annotation=Context)
    ]
    return_ann: Any = (
        list[types.TextContent | types.ImageContent]
        if spec.name == "render_preview"
        else list[dict[str, Any]]
        if spec.name in ("list_templates", "list_generations")
        else dict[str, Any]
    )
    annotations: dict[str, Any] = {"ctx": Context, "return": return_ann}

    if spec.params_model is not tools.EmptyParams:
        for field_name, field_info in spec.params_model.model_fields.items():
            default = inspect.Parameter.empty if field_info.is_required() else field_info.default
            ann = field_info.annotation if field_info.annotation is not None else Any
            sig_params.append(
                inspect.Parameter(
                    field_name,
                    inspect.Parameter.KEYWORD_ONLY,
                    default=default,
                    annotation=ann,
                )
            )
            annotations[field_name] = ann

    _handler.__name__ = spec.name
    _handler.__doc__ = spec.description
    _handler.__signature__ = inspect.Signature(sig_params)  # type: ignore[attr-defined]
    _handler.__annotations__ = annotations
    return _handler


def create_mcp_server(
    *,
    home: Path | str | None = None,
    env: Mapping[str, str] | None = None,
) -> MCPServer:
    """Create and configure the `resumer` MCPServer exposing all registry tools."""
    active_env = os.environ if env is None else env
    server = MCPServer(
        name="resumer",
        version=__version__,
        instructions=SERVER_INSTRUCTIONS,
    )
    for spec in tools.TOOL_SPECS:
        handler = _make_tool_handler(spec, home=home, env=active_env)
        server.tool(name=spec.name, description=spec.description)(handler)
    return server


def run_stdio_server(
    *,
    home: Path | str | None = None,
    env: Mapping[str, str] | None = None,
) -> None:
    """Run the `resumer` MCP server over stdio."""
    server = create_mcp_server(home=home, env=env)
    # The server's logging setup is INFO-level; WeasyPrint and fontTools then log every render
    # step and glyph subset to stderr, which floods agent MCP logs. Keep only their warnings.
    for noisy in ("weasyprint", "fontTools"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    server.run(transport="stdio")
