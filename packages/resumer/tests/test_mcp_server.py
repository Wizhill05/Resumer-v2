"""Integration tests for the `resumer` stdio MCP server."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, types
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.server.mcpserver.exceptions import ToolError as MCPToolError

from resumer import mcp_server
from resumer.store import LocalStore
from resumer.tools import TOOL_SPECS
from resumer_core.schemas.pipeline import TailoredResume

DESIGN_TOOL_NAMES = {spec.name for spec in TOOL_SPECS}


def test_mcp_stdio_initialize_and_tools_list(tmp_path: Path) -> None:
    resumer_home = tmp_path / "resumer-home"
    env = {
        **os.environ,
        "RESUMER_HOME": str(resumer_home),
        "RESUMER_TELEMETRY": "0",
    }

    async def _run():
        server_params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "resumer.cli", "mcp"],
            env=env,
        )
        async with stdio_client(server_params) as (read, write):
            async with ClientSession(read, write) as session:
                init = await session.initialize()
                assert init.server_info.name == "resumer"

                listed = await session.list_tools()
                names = {t.name for t in listed.tools}
                assert names == DESIGN_TOOL_NAMES

                profile_res = await session.call_tool("profile_get", {})
                assert not profile_res.is_error
                data = json.loads(profile_res.content[0].text)
                assert data["document"]["skills"] == []

                # Error propagation returns is_error=True with structured JSON
                err_res = await session.call_tool("delete_experience", {"id": "missing-id"})
                assert err_res.is_error
                assert "not_found" in err_res.content[0].text

    asyncio.run(_run())


def test_mcp_render_preview_attaches_image_content_and_patch_merge(tmp_path: Path) -> None:
    resumer_home = tmp_path / "resumer-home"
    store = LocalStore(home=resumer_home)
    resume = TailoredResume(
        summary="Backend engineer.",
        skills={"Languages": ["Python"]},
        experiences=[],
        projects=[],
        education=[],
        extracurriculars=[],
    ).model_dump()
    gen = store.create_generation(
        status="completed",
        template_id="personal-classic",
        job_title="Engineer",
        company="Acme",
        job_description="Python engineer",
        creativity_mode="proper",
        snapshot={
            "template_id": "personal-classic",
            "manifest": {"id": "personal-classic", "min_font_size": 9.0, "max_font_size": 11.5, "page_margin_mm": 15.0, "target_pages": 1},
            "profile": {"full_name": "Priya Raman", "email": "priya@example.com"},
            "section_order": None,
        },
        session={"status": "completed", "snapshot": {}},
        resume_json=resume,
    )
    gen_id = gen["id"]
    store.close()

    server = mcp_server.create_mcp_server(home=resumer_home, env={"RESUMER_TELEMETRY": "0"})

    async def _run():
        # Verify partial profile_update via MCPServer keeps untouched fields
        await server.call_tool(
            "profile_update",
            {"contact": {"full_name": "Ada", "email": "ada@example.com"}},
        )
        await server.call_tool(
            "profile_update",
            {"contact": {"github_url": "https://github.com/ada"}},
        )
        got = await server.call_tool("profile_get", {})
        payload = json.loads(got.content[0].text)
        assert payload["document"]["contact"]["full_name"] == "Ada"
        assert payload["document"]["contact"]["github_url"] == "https://github.com/ada"

        preview = await server.call_tool("render_preview", {"generation_id": gen_id})
        assert len(preview.content) == 2
        assert isinstance(preview.content[0], types.TextContent)
        assert isinstance(preview.content[1], types.ImageContent)
        assert preview.content[1].mime_type == "image/png"

        with pytest.raises(MCPToolError):
            await server.call_tool("delete_project", {"id": "does-not-exist"})

    asyncio.run(_run())
