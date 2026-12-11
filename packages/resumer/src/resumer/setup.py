"""Agent setup wizard, dry-run planner, uninstaller, and plugin exporter."""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from importlib import resources
import json
import os
from pathlib import Path
import shutil
import sys
from typing import Any, Callable, Mapping, Sequence

import tomlkit
from tomlkit.exceptions import TOMLKitError

from resumer import __version__
from resumer.agents import (
    AGENTS,
    Agent,
    ConfigChange,
    backup_path_for,
    detect_agents,
    get_agent,
    load_json_config_text,
    resolve_mcp_command,
)

SKILL_NAMES: tuple[str, ...] = (
    "resumer-tailor",
    "resumer-profile-builder",
    "resumer-review",
)

PLUGIN_KINDS: tuple[str, ...] = ("claude", "codex", "cursor")
PLUGIN_AUTHOR = "Aryan Singh"
PLUGIN_HOMEPAGE = "https://agents.resumer.buzz"
PLUGIN_DESCRIPTION = "Local-first résumé tailoring, profile building, and layout review."

DEFAULT_TELEMETRY_NOTICE = (
    "Anonymous usage telemetry is enabled (no résumé content or paths). "
    "Run `resumer telemetry off` or set RESUMER_TELEMETRY=0 to disable."
)


@dataclass(frozen=True)
class PlannedFileAction:
    """Planned create/modify/remove/manual action on a single agent config file."""

    agent_id: str
    path: Path
    action: str  # "create" | "modify" | "remove" | "manual" | "noop"
    backup_path: Path | None
    description: str
    snippet: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "path": str(self.path),
            "action": self.action,
            "backup_path": str(self.backup_path) if self.backup_path else None,
            "description": self.description,
            "snippet": self.snippet,
        }


@dataclass(frozen=True)
class PlannedSkillAction:
    """Planned install/remove of the bundled Resumer skills into a skills directory."""

    agent_ids: tuple[str, ...]
    skills_dir: Path
    skill_names: tuple[str, ...]
    action: str  # "install" | "remove"

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent_ids": list(self.agent_ids),
            "skills_dir": str(self.skills_dir),
            "skill_names": list(self.skill_names),
            "action": self.action,
        }


@dataclass(frozen=True)
class ManualStep:
    """A manual configuration step required when a file cannot be edited automatically."""

    agent_id: str
    path: Path
    reason: str
    snippet: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "path": str(self.path),
            "reason": self.reason,
            "snippet": self.snippet,
        }


@dataclass
class SetupPlan:
    """Complete plan of config edits, backups, skill copies, and manual steps."""

    agent_ids: list[str]
    home: Path
    env: dict[str, str]
    command: str
    args: list[str]
    uninstall: bool = False
    file_actions: list[PlannedFileAction] = field(default_factory=list)
    skill_actions: list[PlannedSkillAction] = field(default_factory=list)
    manual_steps: list[ManualStep] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent_ids": list(self.agent_ids),
            "command": self.command,
            "args": list(self.args),
            "uninstall": self.uninstall,
            "file_actions": [item.to_dict() for item in self.file_actions],
            "skill_actions": [item.to_dict() for item in self.skill_actions],
            "manual_steps": [item.to_dict() for item in self.manual_steps],
        }


@dataclass
class SetupResult:
    """Outcome of applying a SetupPlan."""

    agent_ids: list[str]
    uninstall: bool
    config_changes: list[ConfigChange] = field(default_factory=list)
    skill_paths: list[Path] = field(default_factory=list)
    manual_steps: list[ManualStep] = field(default_factory=list)
    ok: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "agent_ids": list(self.agent_ids),
            "uninstall": self.uninstall,
            "config_changes": [change.to_dict() for change in self.config_changes],
            "skill_paths": [str(p) for p in self.skill_paths],
            "manual_steps": [step.to_dict() for step in self.manual_steps],
        }


def _inspect_agent_plan(
    agent: Agent,
    home: Path,
    env: Mapping[str, str],
    command: str,
    args: list[str],
    *,
    uninstall: bool,
) -> tuple[PlannedFileAction, ManualStep | None]:
    """Inspect an agent's config path without modifying disk to build its PlannedFileAction."""
    path = agent.mcp_config_path(home, env)
    snippet = agent.mcp_snippet(command, args)

    if agent.jsonc_fallback and not path.exists():
        jsonc_path = path.with_suffix(".jsonc")
        if jsonc_path.exists():
            reason = (
                f"Found {jsonc_path.name} without {path.name}; edit manually."
            )
            step = ManualStep(
                agent_id=agent.id,
                path=jsonc_path,
                reason=reason,
                snippet=None if uninstall else snippet,
            )
            return (
                PlannedFileAction(
                    agent_id=agent.id,
                    path=jsonc_path,
                    action="manual",
                    backup_path=None,
                    description=reason,
                    snippet=step.snippet,
                ),
                step,
            )

    if not path.exists():
        if uninstall:
            return (
                PlannedFileAction(
                    agent_id=agent.id,
                    path=path,
                    action="noop",
                    backup_path=None,
                    description=f"{path} does not exist; nothing to remove.",
                ),
                None,
            )
        return (
            PlannedFileAction(
                agent_id=agent.id,
                path=path,
                action="create",
                backup_path=None,
                description=f"Create {path} with resumer MCP server.",
            ),
            None,
        )

    # Existing file: validate parseability to detect manual fallbacks up front.
    try:
        raw_text = path.read_text(encoding="utf-8")
        if agent.config_format == "toml":
            parsed: Any = tomlkit.parse(raw_text)
        else:
            parsed = load_json_config_text(raw_text)
    except (OSError, json.JSONDecodeError, TOMLKitError) as exc:
        reason = f"Existing {path.name} is invalid {agent.config_format.upper()} ({exc}); edit manually."
        step = ManualStep(
            agent_id=agent.id,
            path=path,
            reason=reason,
            snippet=None if uninstall else snippet,
        )
        return (
            PlannedFileAction(
                agent_id=agent.id,
                path=path,
                action="manual",
                backup_path=None,
                description=reason,
                snippet=step.snippet,
            ),
            step,
        )

    if not isinstance(parsed, dict):
        reason = f"Existing {path.name} is not a mapping/object; edit manually."
        step = ManualStep(
            agent_id=agent.id,
            path=path,
            reason=reason,
            snippet=None if uninstall else snippet,
        )
        return (
            PlannedFileAction(
                agent_id=agent.id,
                path=path,
                action="manual",
                backup_path=None,
                description=reason,
                snippet=step.snippet,
            ),
            step,
        )

    bpath = backup_path_for(path)
    planned_backup = bpath if not bpath.exists() else None
    if uninstall:
        return (
            PlannedFileAction(
                agent_id=agent.id,
                path=path,
                action="remove",
                backup_path=planned_backup,
                description=f"Remove resumer MCP server from {path}.",
            ),
            None,
        )
    return (
        PlannedFileAction(
            agent_id=agent.id,
            path=path,
            action="modify",
            backup_path=planned_backup,
            description=f"Update {path} with resumer MCP server.",
        ),
        None,
    )


def plan(
    agent_ids: Sequence[str],
    home: Path,
    env: Mapping[str, str],
    *,
    uninstall: bool = False,
) -> SetupPlan:
    """Build a SetupPlan for the given agent IDs without touching disk."""
    home_path = Path(home)
    env_copy = dict(env)

    deduped_ids: list[str] = []
    seen_ids: set[str] = set()
    for agent_id in agent_ids:
        if agent_id not in seen_ids:
            get_agent(agent_id)  # validate
            deduped_ids.append(agent_id)
            seen_ids.add(agent_id)

    command, args = resolve_mcp_command(env_copy)
    file_actions: list[PlannedFileAction] = []
    manual_steps: list[ManualStep] = []
    skills_by_dir: dict[Path, list[str]] = {}

    for agent_id in deduped_ids:
        agent = get_agent(agent_id)
        f_action, m_step = _inspect_agent_plan(
            agent,
            home_path,
            env_copy,
            command,
            args,
            uninstall=uninstall,
        )
        file_actions.append(f_action)
        if m_step is not None:
            manual_steps.append(m_step)

        sdir = agent.skills_dir(home_path, env_copy)
        skills_by_dir.setdefault(sdir, []).append(agent_id)

    skill_actions = [
        PlannedSkillAction(
            agent_ids=tuple(a_ids),
            skills_dir=sdir,
            skill_names=SKILL_NAMES,
            action="remove" if uninstall else "install",
        )
        for sdir, a_ids in skills_by_dir.items()
    ]

    return SetupPlan(
        agent_ids=deduped_ids,
        home=home_path,
        env=env_copy,
        command=command,
        args=args,
        uninstall=uninstall,
        file_actions=file_actions,
        skill_actions=skill_actions,
        manual_steps=manual_steps,
    )


def _read_bundled_skill(skill_name: str) -> str:
    skill_ref = resources.files("resumer").joinpath("skills", skill_name, "SKILL.md")
    return skill_ref.read_text(encoding="utf-8")


def _install_skills_into(skills_dir: Path, skill_names: Sequence[str]) -> list[Path]:
    written: list[Path] = []
    skills_dir.mkdir(parents=True, exist_ok=True)
    for skill_name in skill_names:
        dest_dir = skills_dir / skill_name
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_file = dest_dir / "SKILL.md"
        dest_file.write_text(_read_bundled_skill(skill_name), encoding="utf-8")
        written.append(dest_file)
    return written


def _remove_skills_from(skills_dir: Path, skill_names: Sequence[str]) -> list[Path]:
    removed: list[Path] = []
    for skill_name in skill_names:
        dest_dir = skills_dir / skill_name
        if dest_dir.exists():
            shutil.rmtree(dest_dir)
            removed.append(dest_dir)
    return removed


def apply(setup_plan: SetupPlan) -> SetupResult:
    """Execute a SetupPlan, writing MCP configs (with backups) and skills."""
    config_changes: list[ConfigChange] = []
    manual_steps: list[ManualStep] = []
    skill_paths: list[Path] = []

    for agent_id in setup_plan.agent_ids:
        agent = get_agent(agent_id)
        if setup_plan.uninstall:
            change = agent.remove(setup_plan.home, setup_plan.env)
        else:
            change = agent.install(
                setup_plan.home,
                setup_plan.env,
                setup_plan.command,
                setup_plan.args,
            )
        config_changes.append(change)
        if change.status == "manual":
            manual_steps.append(
                ManualStep(
                    agent_id=change.agent_id,
                    path=change.path,
                    reason=change.description,
                    snippet=change.snippet,
                )
            )

    for skill_action in setup_plan.skill_actions:
        if setup_plan.uninstall:
            skill_paths.extend(
                _remove_skills_from(skill_action.skills_dir, skill_action.skill_names)
            )
        else:
            skill_paths.extend(
                _install_skills_into(skill_action.skills_dir, skill_action.skill_names)
            )

    return SetupResult(
        agent_ids=list(setup_plan.agent_ids),
        uninstall=setup_plan.uninstall,
        config_changes=config_changes,
        skill_paths=skill_paths,
        manual_steps=manual_steps,
        ok=True,
    )


def interactive_select(
    agents: Sequence[Agent],
    detected_ids: set[str],
    *,
    input_fn: Callable[[str], str] = input,
    output_fn: Callable[[str], Any] = print,
) -> list[str]:
    """Stdlib-only interactive multi-select for choosing agents."""
    selected: set[str] = {a.id for a in agents if a.id in detected_ids}

    while True:
        output_fn("Select agents to configure:")
        for idx, agent in enumerate(agents, start=1):
            mark = "x" if agent.id in selected else " "
            suffix = " (detected)" if agent.id in detected_ids else ""
            output_fn(f"  {idx}. [{mark}] {agent.display_name} ({agent.id}){suffix}")
        output_fn("Type numbers to toggle, 'a' for all, Enter to accept, 'q' to cancel.")
        try:
            raw = input_fn("> ").strip()
        except (EOFError, KeyboardInterrupt):
            return []

        if raw == "":
            return [agent.id for agent in agents if agent.id in selected]

        lower = raw.lower()
        if lower in {"q", "quit"}:
            return []
        if lower in {"a", "all"}:
            if len(selected) == len(agents):
                selected.clear()
            else:
                selected = {agent.id for agent in agents}
            continue

        tokens = raw.replace(",", " ").split()
        invalid = False
        for token in tokens:
            if token.isdigit():
                num = int(token)
                if 1 <= num <= len(agents):
                    aid = agents[num - 1].id
                    if aid in selected:
                        selected.remove(aid)
                    else:
                        selected.add(aid)
                    continue
            invalid = True
        if invalid:
            output_fn(f"Invalid selection: {raw}")


def export_plugin(kind: str, dest: Path | str) -> dict[str, Any]:
    """Export a plugin directory for `claude`, `codex`, or `cursor` from bundled skills."""
    normalized = kind.strip().lower()
    if normalized not in PLUGIN_KINDS:
        valid = ", ".join(PLUGIN_KINDS)
        raise ValueError(f"Unknown plugin kind '{kind}'. Expected one of: {valid}")

    dest_path = Path(dest)
    dest_path.mkdir(parents=True, exist_ok=True)

    manifest_dir_name = f".{normalized}-plugin"
    manifest_dir = dest_path / manifest_dir_name
    manifest_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = manifest_dir / "plugin.json"

    manifest: dict[str, Any] = {
        "name": "resumer",
        "version": __version__,
        "description": PLUGIN_DESCRIPTION,
        "author": PLUGIN_AUTHOR,
        "homepage": PLUGIN_HOMEPAGE,
    }
    if normalized == "codex":
        manifest["skills"] = "./skills/"
        manifest["mcpServers"] = "./.mcp.json"

    manifest_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    mcp_entry: dict[str, Any] = {
        "command": "uvx",
        "args": ["agent-resumer", "mcp"],
    }
    if normalized == "claude":
        mcp_entry = {
            "type": "stdio",
            "command": "uvx",
            "args": ["agent-resumer", "mcp"],
            "env": {},
        }

    mcp_path = dest_path / ".mcp.json"
    mcp_path.write_text(
        json.dumps({"mcpServers": {"resumer": mcp_entry}}, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    skills_root = dest_path / "skills"
    written_skills = _install_skills_into(skills_root, SKILL_NAMES)

    return {
        "kind": normalized,
        "dest": str(dest_path),
        "manifest": str(manifest_path),
        "mcp_config": str(mcp_path),
        "skills": [str(p) for p in written_skills],
    }


# Printed after setup so an agent that ran the installer for its user knows
# what to do next (the agents.resumer.buzz prompt is just "run setup").
AGENT_NEXT_STEPS = (
    "\nIf you are an AI agent setting this up for your user: reload or restart your MCP "
    "connection so the resumer tools appear, then call profile_get. If the profile is empty, "
    "ask the user for an old résumé PDF (import_pdf) and which local repos you may read, and "
    "build the profile with them. Use the resumer-tailor skill when they send a job."
)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Register CLI arguments for `resumer setup`."""
    parser.add_argument(
        "--agent",
        action="append",
        dest="agent",
        default=None,
        metavar="NAME",
        help="Configure only the specified agent(s) (repeatable).",
    )
    parser.add_argument(
        "--yes",
        "-y",
        action="store_true",
        default=False,
        help="Skip interactive prompts and confirmations.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=False,
        help="Show planned changes without writing any files.",
    )
    parser.add_argument(
        "--uninstall",
        action="store_true",
        default=False,
        help="Remove Resumer MCP entries and bundled skills for selected agents.",
    )
    parser.add_argument(
        "--export-plugin",
        nargs=2,
        metavar=("KIND", "DIR"),
        default=None,
        help="Export a plugin directory for claude, codex, or cursor.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        # SUPPRESS keeps a top-level `resumer --json setup` from being reset to False here.
        default=argparse.SUPPRESS,
        help="Output machine-readable JSON.",
    )


def _print_plan(setup_plan: SetupPlan, echo: Callable[[str], Any]) -> None:
    verb = "Uninstall plan" if setup_plan.uninstall else "Setup plan"
    echo(f"\n{verb}:")
    for fa in setup_plan.file_actions:
        line = f"  [{fa.action}] {fa.path}"
        if fa.backup_path:
            line += f" (backup -> {fa.backup_path})"
        echo(line)
    for sa in setup_plan.skill_actions:
        names = ", ".join(sa.skill_names)
        echo(f"  [skills:{sa.action}] {sa.skills_dir} ({names})")
    if setup_plan.manual_steps:
        echo("\nManual steps:")
        for step in setup_plan.manual_steps:
            echo(f"  - {step.agent_id} ({step.path}): {step.reason}")
            if step.snippet:
                echo(step.snippet)


def _run_optional_doctor(echo: Callable[[str], Any]) -> bool | None:
    try:
        from resumer.doctor import run_doctor
    except ImportError:
        return None
    try:
        return bool(run_doctor(echo))
    except Exception:
        return None


def _get_telemetry_notice(home: Path, env: Mapping[str, str]) -> str:
    """Return the telemetry line for setup: the notice when enabled, else the actual status.

    Printing "telemetry is enabled" to someone who set RESUMER_TELEMETRY=0, DO_NOT_TRACK=1, or ran
    `resumer telemetry off` would be wrong, so this checks the same switches capture_event does.
    """
    try:
        from resumer.store import LocalStore
        from resumer.telemetry import notice_text, telemetry_status
    except ImportError:
        return DEFAULT_TELEMETRY_NOTICE
    try:
        resumer_home = Path(env["RESUMER_HOME"]) if env.get("RESUMER_HOME") else home / ".resumer"
        # Only read an existing store: setup must not create files outside the agents' configs.
        if (resumer_home / "resumer.db").exists():
            store = LocalStore(resumer_home, env=env)
            try:
                enabled, reason = telemetry_status(store, env=env)
            finally:
                store.close()
        else:
            enabled, reason = telemetry_status(None, env=env)
        return str(notice_text()) if enabled else f"Telemetry: off ({reason})."
    except Exception:
        return DEFAULT_TELEMETRY_NOTICE


def _maybe_run_login(
    home: Path,
    env: Mapping[str, str],
    input_fn: Callable[[str], str],
    output_fn: Callable[[str], Any],
) -> None:
    try:
        answer = input_fn("Sign in to sync across devices? [y/N] ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return
    if answer not in {"y", "yes"}:
        return

    try:
        from resumer.cloud import (
            CloudClient,
            CloudError,
            login_flow,
            resolve_api_url,
            resolve_resumer_home,
        )
    except ImportError:
        return

    resumer_home = (
        Path(env["RESUMER_HOME"])
        if env.get("RESUMER_HOME")
        else home / ".resumer"
    )
    api_url = resolve_api_url(resumer_home, env)
    client = CloudClient(api_url=api_url)
    try:
        creds = login_flow(client, home=resumer_home, echo=output_fn)
        email = creds.user.get("email") or "your account"
        output_fn(f"Signed in as {email}.")
    except CloudError as exc:
        output_fn(f"Sign-in skipped: {exc}")
    finally:
        client.close()


def run(
    args: argparse.Namespace,
    *,
    home: Path | None = None,
    env: Mapping[str, str] | None = None,
    input_fn: Callable[[str], str] = input,
    output_fn: Callable[[str], Any] = print,
    is_tty: bool | None = None,
) -> int:
    """CLI entry point for `resumer setup`."""
    active_home = Path.home() if home is None else Path(home)
    active_env = dict(os.environ if env is None else env)
    as_json = bool(getattr(args, "json", False))
    yes = bool(getattr(args, "yes", False))
    dry_run = bool(getattr(args, "dry_run", False))
    uninstall = bool(getattr(args, "uninstall", False))
    export_arg = getattr(args, "export_plugin", None)
    requested_agents = getattr(args, "agent", None)
    tty = sys.stdin.isatty() if is_tty is None else is_tty

    if export_arg:
        kind, dest_dir = export_arg
        try:
            exported = export_plugin(kind, dest_dir)
        except ValueError as exc:
            if as_json:
                output_fn(json.dumps({"ok": False, "error": str(exc)}, indent=2))
            else:
                output_fn(str(exc))
            return 2
        if as_json:
            output_fn(json.dumps({"ok": True, "export": exported}, indent=2))
        else:
            output_fn(f"Exported {exported['kind']} plugin to {exported['dest']}")
        return 0

    if not as_json:
        output_fn(f"resumer {__version__}")

    if requested_agents:
        try:
            for aid in requested_agents:
                get_agent(aid)
        except KeyError as exc:
            if as_json:
                output_fn(json.dumps({"ok": False, "error": str(exc)}, indent=2))
            else:
                output_fn(str(exc))
            return 2
        selected_ids = list(requested_agents)
    else:
        detected = detect_agents(active_home, active_env)
        detected_ids = {a.id for a in detected}
        if yes or as_json or not tty:
            selected_ids = [a.id for a in detected]
        else:
            selected_ids = interactive_select(
                AGENTS,
                detected_ids,
                input_fn=input_fn,
                output_fn=output_fn,
            )

    if not selected_ids:
        if as_json:
            output_fn(
                json.dumps(
                    {"ok": True, "dry_run": dry_run, "agent_ids": [], "message": "No agents selected."},
                    indent=2,
                )
            )
        else:
            output_fn("No agents selected. Nothing to do.")
        return 0

    setup_plan = plan(selected_ids, active_home, active_env, uninstall=uninstall)

    if not as_json:
        _print_plan(setup_plan, output_fn)

    if dry_run:
        if as_json:
            output_fn(
                json.dumps(
                    {"ok": True, "dry_run": True, "plan": setup_plan.to_dict()},
                    indent=2,
                )
            )
        else:
            output_fn("\nDry run complete; no files were modified.")
        return 0

    if not yes and not as_json:
        try:
            confirm = input_fn("\nProceed? [Y/n] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            output_fn("Cancelled.")
            return 0
        if confirm in {"n", "no"}:
            output_fn("Cancelled.")
            return 0

    result = apply(setup_plan)

    doctor_ok: bool | None = None
    doctor_lines: list[str] = []
    notice = _get_telemetry_notice(active_home, active_env)

    if not uninstall:
        if as_json:
            doctor_ok = _run_optional_doctor(doctor_lines.append)
        else:
            for change in result.config_changes:
                output_fn(f"  {change.agent_id}: {change.description}")
                if change.status == "manual" and change.snippet:
                    output_fn(change.snippet)
            doctor_ok = _run_optional_doctor(output_fn)
            output_fn(notice)
            if not yes and tty:
                _maybe_run_login(active_home, active_env, input_fn, output_fn)
            output_fn('Next: ask your agent "tailor my résumé to <job link>"')
            output_fn(AGENT_NEXT_STEPS)
    elif not as_json:
        for change in result.config_changes:
            output_fn(f"  {change.agent_id}: {change.description}")
        output_fn("Uninstall complete.")

    if as_json:
        payload: dict[str, Any] = {
            "ok": result.ok,
            "dry_run": False,
            "plan": setup_plan.to_dict(),
            "result": result.to_dict(),
            "telemetry_notice": notice,
        }
        if not uninstall:
            payload["agent_next_steps"] = AGENT_NEXT_STEPS
        if doctor_ok is not None:
            payload["doctor_ok"] = doctor_ok
            payload["doctor_output"] = doctor_lines
        output_fn(json.dumps(payload, indent=2))

    return 0
