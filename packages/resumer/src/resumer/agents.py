"""Agent definitions, detection, and per-format MCP config management."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import shutil
from typing import Any, Callable, Mapping

import tomlkit
from tomlkit.exceptions import TOMLKitError

BACKUP_SUFFIX = ".resumer.backup"
# Where uv keeps throwaway `uvx` environments (Linux, macOS, Windows). `uv tool install` puts
# stable executables under `.../share/uv/tools/...`, which must NOT count as ephemeral.
EPHEMERAL_PATH_MARKERS = ("archive-v", ".cache/uv/", "/Caches/uv/", "/uv/cache/")


@dataclass(frozen=True)
class ConfigChange:
    """Result of installing or removing an agent's MCP configuration entry."""

    agent_id: str
    path: Path
    status: str  # "created" | "updated" | "unchanged" | "removed" | "manual" | "not_found"
    description: str
    backup_path: Path | None = None
    snippet: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "path": str(self.path),
            "status": self.status,
            "description": self.description,
            "backup_path": str(self.backup_path) if self.backup_path else None,
            "snippet": self.snippet,
        }


def _is_ephemeral_uv_path(path_str: str, env: Mapping[str, str]) -> bool:
    """Return True if path_str points inside uv's cache or ephemeral tool dirs."""
    candidates = [path_str]
    try:
        resolved = str(Path(path_str).resolve())
        if resolved != path_str:
            candidates.append(resolved)
    except OSError:
        pass

    uv_cache_dir = (env.get("UV_CACHE_DIR") or "").strip()
    uv_cache_norm = uv_cache_dir.replace("\\", "/").rstrip("/") if uv_cache_dir else ""

    for candidate in candidates:
        norm = candidate.replace("\\", "/")
        for marker in EPHEMERAL_PATH_MARKERS:
            if marker in norm:
                return True
        if uv_cache_norm:
            if norm == uv_cache_norm or norm.startswith(uv_cache_norm + "/"):
                return True
    return False


def resolve_mcp_command(
    env: Mapping[str, str] | None = None,
) -> tuple[str, list[str]]:
    """Resolve the (command, args) pair to invoke `resumer mcp`.

    Uses the absolute path to `resumer` when found on PATH outside uv cache/ephemeral
    directories; otherwise falls back to `("uvx", ["agent-resumer", "mcp"])`.
    """
    active_env = os.environ if env is None else env
    path_env = active_env.get("PATH", "")
    found = shutil.which("resumer", path=path_env) if path_env else None
    if found:
        abs_path = os.path.abspath(found)
        if not _is_ephemeral_uv_path(abs_path, active_env):
            return (abs_path, ["mcp"])
    # GUI-launched agents (Cursor, Antigravity, desktop apps on macOS) often start with a minimal
    # PATH that lacks ~/.local/bin, so pin uvx's absolute path when we can see it.
    uvx = shutil.which("uvx", path=path_env) if path_env else None
    if uvx and not _is_ephemeral_uv_path(os.path.abspath(uvx), active_env):
        return (os.path.abspath(uvx), ["agent-resumer", "mcp"])
    return ("uvx", ["agent-resumer", "mcp"])


def _atomic_write_text(path: Path, text: str) -> None:
    """Write via a temp file in the same dir, then os.replace, so a crash never truncates a live config."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.resumer-tmp")
    tmp.write_text(text, encoding="utf-8")
    try:
        os.chmod(tmp, path.stat().st_mode & 0o777)
    except OSError:
        pass
    os.replace(tmp, path)


def load_json_config_text(text: str) -> Any:
    """Parse an agent's JSON config; an empty or whitespace-only file counts as `{}`.

    Antigravity creates a 0-byte `mcp_config.json` on first run, which is not invalid user data.
    """
    if not text.strip():
        return {}
    return json.loads(text)


def backup_path_for(path: Path) -> Path:
    """Return the `.resumer.backup` sibling path for a config file."""
    return Path(f"{path}{BACKUP_SUFFIX}")


def backup_file(path: Path) -> Path | None:
    """Copy an existing file to `<file>.resumer.backup` if no backup exists yet.

    Keeps the first backup intact on subsequent runs. Returns the backup path
    if `path` exists (whether newly created or already present), else None.
    """
    if not path.exists():
        return None
    bpath = backup_path_for(path)
    if not bpath.exists():
        bpath.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, bpath)
    return bpath


def _claude_base_dir(home: Path, env: Mapping[str, str]) -> Path:
    override = (env.get("CLAUDE_CONFIG_DIR") or "").strip()
    return Path(override) if override else home / ".claude"


def _claude_mcp_path(home: Path, env: Mapping[str, str]) -> Path:
    override = (env.get("CLAUDE_CONFIG_DIR") or "").strip()
    if override:
        return Path(override) / ".claude.json"
    return home / ".claude.json"


def _claude_skills_dir(home: Path, env: Mapping[str, str]) -> Path:
    return _claude_base_dir(home, env) / "skills"


def _codex_base_dir(home: Path, env: Mapping[str, str]) -> Path:
    override = (env.get("CODEX_HOME") or "").strip()
    return Path(override) if override else home / ".codex"


def _codex_mcp_path(home: Path, env: Mapping[str, str]) -> Path:
    return _codex_base_dir(home, env) / "config.toml"


def _opencode_base_dir(home: Path, env: Mapping[str, str]) -> Path:
    xdg = (env.get("XDG_CONFIG_HOME") or "").strip()
    base = Path(xdg) if xdg else home / ".config"
    return base / "opencode"


def _opencode_mcp_path(home: Path, env: Mapping[str, str]) -> Path:
    return _opencode_base_dir(home, env) / "opencode.json"


def _shared_agents_skills_dir(home: Path, env: Mapping[str, str]) -> Path:
    del env
    return home / ".agents" / "skills"


def _cursor_base_dir(home: Path, env: Mapping[str, str]) -> Path:
    del env
    return home / ".cursor"


def _cursor_mcp_path(home: Path, env: Mapping[str, str]) -> Path:
    del env
    return home / ".cursor" / "mcp.json"


def _antigravity_base_dir(home: Path, env: Mapping[str, str]) -> Path:
    del env
    return home / ".gemini" / "config"


def _antigravity_mcp_path(home: Path, env: Mapping[str, str]) -> Path:
    del env
    return home / ".gemini" / "config" / "mcp_config.json"


def _antigravity_skills_dir(home: Path, env: Mapping[str, str]) -> Path:
    del env
    return home / ".gemini" / "config" / "skills"


def _json_snippet(root_key: str, entry: dict[str, Any]) -> str:
    return json.dumps({root_key: {"resumer": entry}}, indent=2, ensure_ascii=False)


def _toml_snippet(command: str, args: list[str]) -> str:
    doc = tomlkit.document()
    servers = tomlkit.table(is_super_table=True)
    entry = tomlkit.table()
    entry["command"] = command
    entry["args"] = list(args)
    servers["resumer"] = entry
    doc["mcp_servers"] = servers
    return tomlkit.dumps(doc).strip()


def _install_json_mcp(
    *,
    agent_id: str,
    path: Path,
    root_key: str,
    entry: dict[str, Any],
    jsonc_fallback: bool = False,
) -> ConfigChange:
    snippet = _json_snippet(root_key, entry)

    if jsonc_fallback and not path.exists():
        jsonc_path = path.with_suffix(".jsonc")
        if jsonc_path.exists():
            return ConfigChange(
                agent_id=agent_id,
                path=jsonc_path,
                status="manual",
                description=(
                    f"Found {jsonc_path.name} without {path.name}; "
                    "add the resumer MCP entry manually."
                ),
                snippet=snippet,
            )

    existed = path.exists()
    data: dict[str, Any]
    if existed:
        try:
            parsed = load_json_config_text(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            return ConfigChange(
                agent_id=agent_id,
                path=path,
                status="manual",
                description=(
                    f"Existing {path.name} is not valid JSON ({exc}); "
                    "left untouched. Add the snippet manually."
                ),
                snippet=snippet,
            )
        if not isinstance(parsed, dict):
            return ConfigChange(
                agent_id=agent_id,
                path=path,
                status="manual",
                description=(
                    f"Existing {path.name} does not contain a JSON object; "
                    "left untouched. Add the snippet manually."
                ),
                snippet=snippet,
            )
        data = parsed
    else:
        data = {}

    existing_root = data.get(root_key)
    if existing_root is not None and not isinstance(existing_root, dict):
        return ConfigChange(
            agent_id=agent_id,
            path=path,
            status="manual",
            description=(
                f"Existing '{root_key}' in {path.name} is not a JSON object; "
                "left untouched. Add the snippet manually."
            ),
            snippet=snippet,
        )

    servers = dict(existing_root) if isinstance(existing_root, dict) else {}
    if existed and servers.get("resumer") == entry:
        return ConfigChange(
            agent_id=agent_id,
            path=path,
            status="unchanged",
            description=f"{path} already has the current resumer MCP entry.",
        )

    bpath = backup_file(path) if existed else None
    servers["resumer"] = entry
    data[root_key] = servers
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")

    status = "updated" if existed else "created"
    action_word = "Updated" if existed else "Created"
    return ConfigChange(
        agent_id=agent_id,
        path=path,
        status=status,
        description=f"{action_word} {path} with {root_key}.resumer.",
        backup_path=bpath,
    )


def _remove_json_mcp(
    *,
    agent_id: str,
    path: Path,
    root_key: str,
    jsonc_fallback: bool = False,
) -> ConfigChange:
    if jsonc_fallback and not path.exists():
        jsonc_path = path.with_suffix(".jsonc")
        if jsonc_path.exists():
            return ConfigChange(
                agent_id=agent_id,
                path=jsonc_path,
                status="manual",
                description=(
                    f"Found {jsonc_path.name} without {path.name}; "
                    f"remove '{root_key}.resumer' manually."
                ),
            )

    if not path.exists():
        return ConfigChange(
            agent_id=agent_id,
            path=path,
            status="not_found",
            description=f"{path} does not exist; nothing to remove.",
        )

    try:
        parsed = load_json_config_text(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        return ConfigChange(
            agent_id=agent_id,
            path=path,
            status="manual",
            description=(
                f"Existing {path.name} is not valid JSON ({exc}); "
                f"remove '{root_key}.resumer' manually."
            ),
        )

    if not isinstance(parsed, dict):
        return ConfigChange(
            agent_id=agent_id,
            path=path,
            status="manual",
            description=(
                f"Existing {path.name} does not contain a JSON object; "
                f"remove '{root_key}.resumer' manually."
            ),
        )

    servers = parsed.get(root_key)
    if not isinstance(servers, dict) or "resumer" not in servers:
        return ConfigChange(
            agent_id=agent_id,
            path=path,
            status="unchanged",
            description=f"No {root_key}.resumer entry in {path}.",
        )

    bpath = backup_file(path)
    del servers["resumer"]
    _atomic_write_text(path, json.dumps(parsed, indent=2, ensure_ascii=False) + "\n")
    return ConfigChange(
        agent_id=agent_id,
        path=path,
        status="removed",
        description=f"Removed {root_key}.resumer from {path}.",
        backup_path=bpath,
    )


def _install_codex_toml(
    *,
    agent_id: str,
    path: Path,
    command: str,
    args: list[str],
) -> ConfigChange:
    snippet = _toml_snippet(command, args)
    existed = path.exists()

    if existed:
        try:
            doc = tomlkit.parse(path.read_text(encoding="utf-8"))
        except (TOMLKitError, OSError) as exc:
            return ConfigChange(
                agent_id=agent_id,
                path=path,
                status="manual",
                description=(
                    f"Existing {path.name} is not valid TOML ({exc}); "
                    "left untouched. Add the snippet manually."
                ),
                snippet=snippet,
            )
    else:
        doc = tomlkit.document()

    servers = doc.get("mcp_servers")
    if servers is not None and not isinstance(servers, dict):
        return ConfigChange(
            agent_id=agent_id,
            path=path,
            status="manual",
            description=(
                f"Existing 'mcp_servers' in {path.name} is not a TOML table; "
                "left untouched. Add the snippet manually."
            ),
            snippet=snippet,
        )

    if existed and isinstance(servers, dict) and "resumer" in servers:
        current = servers["resumer"]
        if (
            isinstance(current, dict)
            and current.get("command") == command
            and list(current.get("args", [])) == list(args)
            and set(current.keys()) == {"command", "args"}
        ):
            return ConfigChange(
                agent_id=agent_id,
                path=path,
                status="unchanged",
                description=f"{path} already has the current [mcp_servers.resumer] entry.",
            )

    bpath = backup_file(path) if existed else None

    if "mcp_servers" not in doc:
        servers_table = tomlkit.table(is_super_table=True)
        doc["mcp_servers"] = servers_table
    else:
        servers_table = doc["mcp_servers"]

    entry = tomlkit.table()
    entry["command"] = command
    entry["args"] = list(args)
    servers_table["resumer"] = entry

    path.parent.mkdir(parents=True, exist_ok=True)
    rendered = tomlkit.dumps(doc)
    if rendered and not rendered.endswith("\n"):
        rendered += "\n"
    _atomic_write_text(path, rendered)

    status = "updated" if existed else "created"
    action_word = "Updated" if existed else "Created"
    return ConfigChange(
        agent_id=agent_id,
        path=path,
        status=status,
        description=f"{action_word} {path} with [mcp_servers.resumer].",
        backup_path=bpath,
    )


def _remove_codex_toml(*, agent_id: str, path: Path) -> ConfigChange:
    if not path.exists():
        return ConfigChange(
            agent_id=agent_id,
            path=path,
            status="not_found",
            description=f"{path} does not exist; nothing to remove.",
        )

    try:
        doc = tomlkit.parse(path.read_text(encoding="utf-8"))
    except (TOMLKitError, OSError) as exc:
        return ConfigChange(
            agent_id=agent_id,
            path=path,
            status="manual",
            description=(
                f"Existing {path.name} is not valid TOML ({exc}); "
                "remove [mcp_servers.resumer] manually."
            ),
        )

    servers = doc.get("mcp_servers")
    if not isinstance(servers, dict) or "resumer" not in servers:
        return ConfigChange(
            agent_id=agent_id,
            path=path,
            status="unchanged",
            description=f"No [mcp_servers.resumer] entry in {path}.",
        )

    bpath = backup_file(path)
    del servers["resumer"]
    rendered = tomlkit.dumps(doc)
    if rendered and not rendered.endswith("\n"):
        rendered += "\n"
    _atomic_write_text(path, rendered)
    return ConfigChange(
        agent_id=agent_id,
        path=path,
        status="removed",
        description=f"Removed [mcp_servers.resumer] from {path}.",
        backup_path=bpath,
    )


@dataclass(frozen=True)
class Agent:
    """Definition of a supported coding agent and its config/skills layout."""

    id: str
    display_name: str
    binary: str
    _marker_dir_fn: Callable[[Path, Mapping[str, str]], Path]
    _mcp_config_path_fn: Callable[[Path, Mapping[str, str]], Path]
    _skills_dir_fn: Callable[[Path, Mapping[str, str]], Path]
    _install_fn: Callable[[Path, str, list[str]], ConfigChange]
    _remove_fn: Callable[[Path], ConfigChange]
    _snippet_fn: Callable[[str, list[str]], str]
    config_format: str = "json"
    jsonc_fallback: bool = False

    def marker_dir(self, home: Path, env: Mapping[str, str]) -> Path:
        return self._marker_dir_fn(Path(home), env)

    def detect(self, home: Path, env: Mapping[str, str]) -> bool:
        """Return True if the agent's marker directory exists or its binary is on PATH."""
        if self.marker_dir(home, env).exists():
            return True
        path_env = env.get("PATH", "")
        if path_env and shutil.which(self.binary, path=path_env):
            return True
        return False

    def mcp_config_path(self, home: Path, env: Mapping[str, str]) -> Path:
        return self._mcp_config_path_fn(Path(home), env)

    def skills_dir(self, home: Path, env: Mapping[str, str]) -> Path:
        return self._skills_dir_fn(Path(home), env)

    def mcp_snippet(self, command: str, args: list[str]) -> str:
        return self._snippet_fn(command, args)

    def install(
        self,
        home: Path,
        env: Mapping[str, str],
        command: str,
        args: list[str],
    ) -> ConfigChange:
        return self._install_fn(self.mcp_config_path(home, env), command, args)

    def remove(self, home: Path, env: Mapping[str, str]) -> ConfigChange:
        return self._remove_fn(self.mcp_config_path(home, env))


AGENTS: tuple[Agent, ...] = (
    Agent(
        id="claude-code",
        display_name="Claude Code",
        binary="claude",
        _marker_dir_fn=_claude_base_dir,
        _mcp_config_path_fn=_claude_mcp_path,
        _skills_dir_fn=_claude_skills_dir,
        _install_fn=lambda path, cmd, args: _install_json_mcp(
            agent_id="claude-code",
            path=path,
            root_key="mcpServers",
            entry={"type": "stdio", "command": cmd, "args": list(args), "env": {}},
        ),
        _remove_fn=lambda path: _remove_json_mcp(
            agent_id="claude-code",
            path=path,
            root_key="mcpServers",
        ),
        _snippet_fn=lambda cmd, args: _json_snippet(
            "mcpServers",
            {"type": "stdio", "command": cmd, "args": list(args), "env": {}},
        ),
        config_format="json",
    ),
    Agent(
        id="codex",
        display_name="Codex",
        binary="codex",
        _marker_dir_fn=_codex_base_dir,
        _mcp_config_path_fn=_codex_mcp_path,
        _skills_dir_fn=_shared_agents_skills_dir,
        _install_fn=lambda path, cmd, args: _install_codex_toml(
            agent_id="codex",
            path=path,
            command=cmd,
            args=list(args),
        ),
        _remove_fn=lambda path: _remove_codex_toml(agent_id="codex", path=path),
        _snippet_fn=_toml_snippet,
        config_format="toml",
    ),
    Agent(
        id="cursor",
        display_name="Cursor",
        binary="cursor",
        _marker_dir_fn=_cursor_base_dir,
        _mcp_config_path_fn=_cursor_mcp_path,
        _skills_dir_fn=_shared_agents_skills_dir,
        _install_fn=lambda path, cmd, args: _install_json_mcp(
            agent_id="cursor",
            path=path,
            root_key="mcpServers",
            entry={"command": cmd, "args": list(args)},
        ),
        _remove_fn=lambda path: _remove_json_mcp(
            agent_id="cursor",
            path=path,
            root_key="mcpServers",
        ),
        _snippet_fn=lambda cmd, args: _json_snippet(
            "mcpServers",
            {"command": cmd, "args": list(args)},
        ),
        config_format="json",
    ),
    Agent(
        id="opencode",
        display_name="OpenCode",
        binary="opencode",
        _marker_dir_fn=_opencode_base_dir,
        _mcp_config_path_fn=_opencode_mcp_path,
        _skills_dir_fn=_shared_agents_skills_dir,
        _install_fn=lambda path, cmd, args: _install_json_mcp(
            agent_id="opencode",
            path=path,
            root_key="mcp",
            entry={"type": "local", "command": [cmd, *args], "enabled": True},
            jsonc_fallback=True,
        ),
        _remove_fn=lambda path: _remove_json_mcp(
            agent_id="opencode",
            path=path,
            root_key="mcp",
            jsonc_fallback=True,
        ),
        _snippet_fn=lambda cmd, args: _json_snippet(
            "mcp",
            {"type": "local", "command": [cmd, *args], "enabled": True},
        ),
        config_format="json",
        jsonc_fallback=True,
    ),
    Agent(
        id="antigravity",
        display_name="Antigravity",
        binary="antigravity",
        _marker_dir_fn=_antigravity_base_dir,
        _mcp_config_path_fn=_antigravity_mcp_path,
        _skills_dir_fn=_antigravity_skills_dir,
        _install_fn=lambda path, cmd, args: _install_json_mcp(
            agent_id="antigravity",
            path=path,
            root_key="mcpServers",
            entry={"command": cmd, "args": list(args)},
        ),
        _remove_fn=lambda path: _remove_json_mcp(
            agent_id="antigravity",
            path=path,
            root_key="mcpServers",
        ),
        _snippet_fn=lambda cmd, args: _json_snippet(
            "mcpServers",
            {"command": cmd, "args": list(args)},
        ),
        config_format="json",
    ),
)

AGENTS_BY_ID: dict[str, Agent] = {agent.id: agent for agent in AGENTS}


def get_agent(agent_id: str) -> Agent:
    """Return the Agent definition for `agent_id` or raise KeyError."""
    try:
        return AGENTS_BY_ID[agent_id]
    except KeyError as exc:
        valid = ", ".join(AGENTS_BY_ID)
        raise KeyError(f"Unknown agent '{agent_id}'. Expected one of: {valid}") from exc


def detect_agents(home: Path, env: Mapping[str, str]) -> list[Agent]:
    """Return all supported agents detected in `home` or `env['PATH']`."""
    return [agent for agent in AGENTS if agent.detect(home, env)]
