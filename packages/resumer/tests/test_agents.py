"""Tests for resumer.agents (detection, command resolution, and config formats)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import stat

import pytest
import tomlkit

from resumer.agents import (
    AGENTS,
    AGENTS_BY_ID,
    backup_path_for,
    detect_agents,
    get_agent,
    resolve_mcp_command,
)


def _make_executable(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def test_supported_agent_ids_and_lookup() -> None:
    assert [a.id for a in AGENTS] == [
        "claude-code",
        "codex",
        "cursor",
        "opencode",
        "antigravity",
    ]
    assert set(AGENTS_BY_ID) == {a.id for a in AGENTS}
    with pytest.raises(KeyError):
        get_agent("unknown-agent")


def test_detect_agents_via_marker_dirs_and_env_overrides(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    env: dict[str, str] = {"PATH": ""}

    assert detect_agents(home, env) == []

    # Default marker dirs
    (home / ".cursor").mkdir()
    (home / ".gemini" / "config").mkdir(parents=True)
    assert {a.id for a in detect_agents(home, env)} == {"cursor", "antigravity"}

    # Env overrides for claude-code, codex, opencode
    claude_dir = tmp_path / "custom-claude"
    codex_dir = tmp_path / "custom-codex"
    xdg_dir = tmp_path / "custom-xdg"
    claude_dir.mkdir()
    codex_dir.mkdir()
    (xdg_dir / "opencode").mkdir(parents=True)

    override_env = {
        "PATH": "",
        "CLAUDE_CONFIG_DIR": str(claude_dir),
        "CODEX_HOME": str(codex_dir),
        "XDG_CONFIG_HOME": str(xdg_dir),
    }
    assert {a.id for a in detect_agents(home, override_env)} == {
        "claude-code",
        "codex",
        "cursor",
        "opencode",
        "antigravity",
    }
    assert get_agent("claude-code").mcp_config_path(home, override_env) == claude_dir / ".claude.json"
    assert get_agent("claude-code").skills_dir(home, override_env) == claude_dir / "skills"
    assert get_agent("codex").mcp_config_path(home, override_env) == codex_dir / "config.toml"
    assert get_agent("opencode").mcp_config_path(home, override_env) == xdg_dir / "opencode" / "opencode.json"


def test_detect_agents_via_path_binary(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    fake_bin = tmp_path / "bin"
    _make_executable(fake_bin / "codex")
    _make_executable(fake_bin / "opencode")

    env = {"PATH": str(fake_bin)}
    assert {a.id for a in detect_agents(home, env)} == {"codex", "opencode"}


def test_resolve_mcp_command_normal_vs_ephemeral(tmp_path: Path) -> None:
    # No resumer on PATH -> uvx fallback
    assert resolve_mcp_command({"PATH": ""}) == ("uvx", ["agent-resumer", "mcp"])

    # Normal permanent install on PATH -> absolute path
    good_bin = tmp_path / "usr_local_bin"
    resumer_exe = _make_executable(good_bin / "resumer")
    assert resolve_mcp_command({"PATH": str(good_bin)}) == (str(resumer_exe), ["mcp"])

    # Inside .cache/uv -> uvx fallback
    uv_cache_bin = tmp_path / ".cache" / "uv" / "tools" / "resumer" / "bin"
    _make_executable(uv_cache_bin / "resumer")
    assert resolve_mcp_command({"PATH": str(uv_cache_bin)}) == ("uvx", ["agent-resumer", "mcp"])

    # Inside archive-v0 -> uvx fallback
    archive_bin = tmp_path / "archive-v0" / "abc123" / "bin"
    _make_executable(archive_bin / "resumer")
    assert resolve_mcp_command({"PATH": str(archive_bin)}) == ("uvx", ["agent-resumer", "mcp"])

    # Inside custom UV_CACHE_DIR -> uvx fallback
    custom_cache = tmp_path / "my_custom_cache"
    custom_bin = custom_cache / "env" / "bin"
    _make_executable(custom_bin / "resumer")
    assert resolve_mcp_command(
        {"PATH": str(custom_bin), "UV_CACHE_DIR": str(custom_cache)}
    ) == ("uvx", ["agent-resumer", "mcp"])


def test_claude_code_install_reinstall_backup_and_uninstall(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    env = {"PATH": ""}
    agent = get_agent("claude-code")
    cfg = agent.mcp_config_path(home, env)

    # Pre-existing config with unrelated keys and another MCP server
    original = {
        "theme": "dark",
        "mcpServers": {"other": {"command": "other-mcp", "args": []}},
    }
    cfg.write_text(json.dumps(original, indent=2) + "\n", encoding="utf-8")

    change1 = agent.install(home, env, "uvx", ["agent-resumer", "mcp"])
    assert change1.status == "updated"
    bpath = backup_path_for(cfg)
    assert change1.backup_path == bpath
    assert json.loads(bpath.read_text(encoding="utf-8")) == original

    updated = json.loads(cfg.read_text(encoding="utf-8"))
    assert updated["theme"] == "dark"
    assert updated["mcpServers"]["other"] == {"command": "other-mcp", "args": []}
    assert updated["mcpServers"]["resumer"] == {
        "type": "stdio",
        "command": "uvx",
        "args": ["agent-resumer", "mcp"],
        "env": {},
    }

    # Re-install with identical command is idempotent
    change2 = agent.install(home, env, "uvx", ["agent-resumer", "mcp"])
    assert change2.status == "unchanged"

    # Update with different command keeps FIRST backup intact
    change3 = agent.install(home, env, "/usr/local/bin/resumer", ["mcp"])
    assert change3.status == "updated"
    assert json.loads(bpath.read_text(encoding="utf-8")) == original

    # Uninstall removes only resumer
    removed = agent.remove(home, env)
    assert removed.status == "removed"
    after = json.loads(cfg.read_text(encoding="utf-8"))
    assert "resumer" not in after["mcpServers"]
    assert after["mcpServers"]["other"] == {"command": "other-mcp", "args": []}
    assert after["theme"] == "dark"


def test_codex_toml_preserves_comments_and_other_tables(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    env = {"PATH": ""}
    agent = get_agent("codex")
    cfg = agent.mcp_config_path(home, env)
    cfg.parent.mkdir(parents=True)

    initial_toml = (
        "# Top-level user comment\n"
        'model = "o4-mini"\n\n'
        "[mcp_servers.github]\n"
        "# Keep this comment\n"
        'command = "gh-mcp"\n'
        'args = ["serve"]\n'
    )
    cfg.write_text(initial_toml, encoding="utf-8")

    c1 = agent.install(home, env, "uvx", ["agent-resumer", "mcp"])
    assert c1.status == "updated"
    assert backup_path_for(cfg).read_text(encoding="utf-8") == initial_toml

    text = cfg.read_text(encoding="utf-8")
    assert "# Top-level user comment" in text
    assert "# Keep this comment" in text
    parsed = tomlkit.parse(text)
    assert parsed["model"] == "o4-mini"
    assert parsed["mcp_servers"]["github"]["command"] == "gh-mcp"
    assert parsed["mcp_servers"]["resumer"]["command"] == "uvx"
    assert list(parsed["mcp_servers"]["resumer"]["args"]) == ["agent-resumer", "mcp"]

    # Idempotent re-install
    c2 = agent.install(home, env, "uvx", ["agent-resumer", "mcp"])
    assert c2.status == "unchanged"

    # Uninstall removes only resumer, preserving comments and github
    c3 = agent.remove(home, env)
    assert c3.status == "removed"
    after_text = cfg.read_text(encoding="utf-8")
    assert "# Top-level user comment" in after_text
    assert "# Keep this comment" in after_text
    after = tomlkit.parse(after_text)
    assert "resumer" not in after["mcp_servers"]
    assert after["mcp_servers"]["github"]["command"] == "gh-mcp"


def test_cursor_opencode_antigravity_install_and_uninstall(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    env = {"PATH": ""}

    # Cursor (new file -> no backup)
    cursor = get_agent("cursor")
    c_res = cursor.install(home, env, "uvx", ["agent-resumer", "mcp"])
    assert c_res.status == "created"
    assert c_res.backup_path is None
    assert not backup_path_for(c_res.path).exists()
    assert json.loads(c_res.path.read_text(encoding="utf-8")) == {
        "mcpServers": {"resumer": {"command": "uvx", "args": ["agent-resumer", "mcp"]}}
    }
    assert cursor.skills_dir(home, env) == home / ".agents" / "skills"
    assert cursor.remove(home, env).status == "removed"

    # OpenCode
    opencode = get_agent("opencode")
    o_res = opencode.install(home, env, "uvx", ["agent-resumer", "mcp"])
    assert o_res.status == "created"
    assert json.loads(o_res.path.read_text(encoding="utf-8")) == {
        "mcp": {
            "resumer": {
                "type": "local",
                "command": ["uvx", "agent-resumer", "mcp"],
                "enabled": True,
            }
        }
    }
    assert opencode.remove(home, env).status == "removed"

    # Antigravity
    anti = get_agent("antigravity")
    a_res = anti.install(home, env, "uvx", ["agent-resumer", "mcp"])
    assert a_res.status == "created"
    assert a_res.path == home / ".gemini" / "config" / "mcp_config.json"
    assert anti.skills_dir(home, env) == home / ".gemini" / "config" / "skills"
    assert json.loads(a_res.path.read_text(encoding="utf-8")) == {
        "mcpServers": {"resumer": {"command": "uvx", "args": ["agent-resumer", "mcp"]}}
    }
    assert anti.remove(home, env).status == "removed"


def test_opencode_jsonc_only_manual_fallback(tmp_path: Path) -> None:
    home = tmp_path / "home"
    env = {"PATH": ""}
    agent = get_agent("opencode")
    json_path = agent.mcp_config_path(home, env)
    jsonc_path = json_path.with_suffix(".jsonc")
    jsonc_path.parent.mkdir(parents=True)
    original_content = "// user comments\n{\n  \"theme\": \"dark\"\n}\n"
    jsonc_path.write_text(original_content, encoding="utf-8")

    res = agent.install(home, env, "uvx", ["agent-resumer", "mcp"])
    assert res.status == "manual"
    assert res.path == jsonc_path
    assert res.snippet is not None
    assert '"enabled": true' in res.snippet
    assert not json_path.exists()
    assert jsonc_path.read_text(encoding="utf-8") == original_content

    rem = agent.remove(home, env)
    assert rem.status == "manual"
    assert jsonc_path.read_text(encoding="utf-8") == original_content


def test_invalid_json_and_toml_manual_fallback(tmp_path: Path) -> None:
    home = tmp_path / "home"
    env = {"PATH": ""}

    # Invalid JSON for cursor
    cursor = get_agent("cursor")
    c_path = cursor.mcp_config_path(home, env)
    c_path.parent.mkdir(parents=True)
    bad_json = "{ not valid json"
    c_path.write_text(bad_json, encoding="utf-8")

    c_res = cursor.install(home, env, "uvx", ["agent-resumer", "mcp"])
    assert c_res.status == "manual"
    assert c_res.snippet is not None
    assert c_path.read_text(encoding="utf-8") == bad_json
    assert not backup_path_for(c_path).exists()

    # Invalid TOML for codex
    codex = get_agent("codex")
    t_path = codex.mcp_config_path(home, env)
    t_path.parent.mkdir(parents=True)
    bad_toml = "[mcp_servers\nbroken = "
    t_path.write_text(bad_toml, encoding="utf-8")

    t_res = codex.install(home, env, "uvx", ["agent-resumer", "mcp"])
    assert t_res.status == "manual"
    assert t_res.snippet is not None
    assert t_path.read_text(encoding="utf-8") == bad_toml
    assert not backup_path_for(t_path).exists()


def test_resolve_mcp_command_uv_tool_install_and_absolute_uvx(tmp_path: Path) -> None:
    # `uv tool install agent-resumer` lives under share/uv/tools: a stable install, not an ephemeral uvx env.
    tool_bin = tmp_path / ".local" / "share" / "uv" / "tools" / "resumer" / "bin"
    tool_exe = _make_executable(tool_bin / "resumer")
    assert resolve_mcp_command({"PATH": str(tool_bin)}) == (str(tool_exe), ["mcp"])

    # No stable resumer, but uvx is visible: pin its absolute path so GUI-launched agents with a
    # minimal PATH can still start the server.
    uv_bin = tmp_path / "opt" / "bin"
    uvx_exe = _make_executable(uv_bin / "uvx")
    archive_bin = tmp_path / "archive-v0" / "abc" / "bin"
    _make_executable(archive_bin / "resumer")
    path = os.pathsep.join([str(archive_bin), str(uv_bin)])
    assert resolve_mcp_command({"PATH": path}) == (str(uvx_exe), ["agent-resumer", "mcp"])


def test_empty_json_config_is_treated_as_empty_object(tmp_path: Path) -> None:
    """Antigravity creates a 0-byte ~/.gemini/config/mcp_config.json; setup must fill it in."""
    home = tmp_path / "home"
    cfg = home / ".gemini" / "config" / "mcp_config.json"
    cfg.parent.mkdir(parents=True)
    cfg.write_text("", encoding="utf-8")
    agent = get_agent("antigravity")
    change = agent.install(home, {"PATH": ""}, "uvx", ["agent-resumer", "mcp"])
    assert change.status == "updated"
    assert json.loads(cfg.read_text(encoding="utf-8")) == {
        "mcpServers": {"resumer": {"command": "uvx", "args": ["agent-resumer", "mcp"]}}
    }
    assert Path(f"{cfg}.resumer.backup").read_text(encoding="utf-8") == ""
    assert agent.remove(home, {"PATH": ""}).status == "removed"
