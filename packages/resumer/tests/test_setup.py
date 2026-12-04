"""Tests for resumer.setup (plan, apply, isolation, interactive picker, CLI, plugin export)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest

from resumer import __version__
from resumer.agents import AGENTS, backup_path_for
from resumer.setup import (
    SKILL_NAMES,
    add_arguments,
    apply,
    export_plugin,
    interactive_select,
    plan,
    run,
)


def _snapshot_tree(root: Path) -> dict[str, bytes]:
    """Capture every file path (relative to root) and its raw byte content."""
    snap: dict[str, bytes] = {}
    if not root.exists():
        return snap
    for p in sorted(root.rglob("*")):
        if p.is_file():
            snap[str(p.relative_to(root))] = p.read_bytes()
    return snap


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    add_arguments(parser)
    return parser.parse_args(argv)


def test_dry_run_writes_nothing(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    (home / ".cursor").mkdir()
    (home / ".cursor" / "mcp.json").write_text('{"mcpServers": {}}\n', encoding="utf-8")
    before = _snapshot_tree(home)

    output: list[str] = []
    args = _parse_args(["--agent", "cursor", "--dry-run", "--json"])
    code = run(args, home=home, env={"PATH": ""}, output_fn=output.append, is_tty=False)

    assert code == 0
    assert _snapshot_tree(home) == before
    payload = json.loads("\n".join(output))
    assert payload["ok"] is True
    assert payload["dry_run"] is True
    assert payload["plan"]["agent_ids"] == ["cursor"]


def test_single_agent_isolation_snapshot(tmp_path: Path) -> None:
    """--agent claude-code touches NOTHING outside claude-code's config and skills dir."""
    home = tmp_path / "home"
    home.mkdir()

    # Populate files for all other agents and unrelated user files
    (home / ".codex").mkdir()
    (home / ".codex" / "config.toml").write_text('model = "o4-mini"\n', encoding="utf-8")
    (home / ".cursor").mkdir()
    (home / ".cursor" / "mcp.json").write_text('{"mcpServers": {}}\n', encoding="utf-8")
    (home / ".config" / "opencode").mkdir(parents=True)
    (home / ".config" / "opencode" / "opencode.json").write_text("{}\n", encoding="utf-8")
    (home / ".gemini" / "config").mkdir(parents=True)
    (home / ".gemini" / "config" / "mcp_config.json").write_text("{}\n", encoding="utf-8")
    (home / ".agents" / "skills" / "other-skill").mkdir(parents=True)
    (home / ".agents" / "skills" / "other-skill" / "SKILL.md").write_text("keep\n", encoding="utf-8")
    (home / ".bashrc").write_text("export FOO=1\n", encoding="utf-8")

    before = _snapshot_tree(home)

    args = _parse_args(["--agent", "claude-code", "--yes"])
    output: list[str] = []
    code = run(args, home=home, env={"PATH": ""}, output_fn=output.append, is_tty=False)
    assert code == 0

    after = _snapshot_tree(home)
    changed_or_added = {
        rel for rel, content in after.items() if before.get(rel) != content
    }
    deleted = set(before) - set(after)
    assert deleted == set()

    expected_allowed = {
        ".claude.json",
        *(f".claude/skills/{name}/SKILL.md" for name in SKILL_NAMES),
    }
    assert changed_or_added == expected_allowed


def test_apply_install_idempotent_and_uninstall_preserves_other_skills(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    env = {"PATH": ""}

    # Pre-existing unrelated skill in shared skills dir
    other_skill = home / ".agents" / "skills" / "custom-skill" / "SKILL.md"
    other_skill.parent.mkdir(parents=True)
    other_skill.write_text("# Keep me\n", encoding="utf-8")

    # Pre-existing cursor config
    cursor_cfg = home / ".cursor" / "mcp.json"
    cursor_cfg.parent.mkdir(parents=True)
    cursor_cfg.write_text('{"mcpServers": {"keep": {"command": "x", "args": []}}}\n', encoding="utf-8")

    p1 = plan(["cursor", "codex"], home, env)
    # Shared ~/.agents/skills should be deduplicated into one skill action
    assert len(p1.skill_actions) == 1
    assert p1.skill_actions[0].skills_dir == home / ".agents" / "skills"

    r1 = apply(p1)
    assert r1.ok is True
    assert backup_path_for(cursor_cfg).exists()
    for skill in SKILL_NAMES:
        skill_file = home / ".agents" / "skills" / skill / "SKILL.md"
        assert skill_file.exists()
        assert f"name: {skill}" in skill_file.read_text(encoding="utf-8")

    # Re-apply is idempotent
    r2 = apply(plan(["cursor", "codex"], home, env))
    assert all(c.status == "unchanged" for c in r2.config_changes)

    # Uninstall removes only resumer entries and our 3 skills
    r3 = apply(plan(["cursor", "codex"], home, env, uninstall=True))
    assert r3.ok is True
    assert other_skill.exists()
    for skill in SKILL_NAMES:
        assert not (home / ".agents" / "skills" / skill).exists()
    cursor_data = json.loads(cursor_cfg.read_text(encoding="utf-8"))
    assert "resumer" not in cursor_data["mcpServers"]
    assert "keep" in cursor_data["mcpServers"]


def test_interactive_select_toggle_all_and_accept() -> None:
    # Start with claude-code detected; toggle 1 off, toggle 2 and 3 on, then Enter
    responses = iter(["1", "2 3", ""])
    output: list[str] = []
    selected = interactive_select(
        AGENTS,
        detected_ids={"claude-code"},
        input_fn=lambda _: next(responses),
        output_fn=output.append,
    )
    assert selected == ["codex", "cursor"]

    # Toggle all with 'a', then Enter
    responses_all = iter(["a", ""])
    selected_all = interactive_select(
        AGENTS,
        detected_ids=set(),
        input_fn=lambda _: next(responses_all),
        output_fn=lambda _: None,
    )
    assert selected_all == [a.id for a in AGENTS]

    # Cancel with 'q'
    responses_cancel = iter(["q"])
    assert (
        interactive_select(
            AGENTS,
            detected_ids={"claude-code"},
            input_fn=lambda _: next(responses_cancel),
            output_fn=lambda _: None,
        )
        == []
    )


def test_run_login_prompt_interactive_only(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    prompts_seen: list[str] = []

    def fake_input(prompt: str) -> str:
        prompts_seen.append(prompt)
        return ""  # Accept default (Y for proceed, N for login)

    # With --yes, no prompts at all (even when is_tty=True)
    args_yes = _parse_args(["--agent", "claude-code", "--yes"])
    assert run(args_yes, home=home, env={"PATH": ""}, input_fn=fake_input, output_fn=lambda _: None, is_tty=True) == 0
    assert prompts_seen == []

    # Interactive + is_tty=True asks Proceed and Sign-in
    args_interactive = _parse_args(["--agent", "claude-code"])
    assert run(
        args_interactive,
        home=home,
        env={"PATH": ""},
        input_fn=fake_input,
        output_fn=lambda _: None,
        is_tty=True,
    ) == 0
    assert any("Proceed" in p for p in prompts_seen)
    assert any("Sign in" in p for p in prompts_seen)

    # Non-TTY skips Sign-in prompt
    prompts_seen.clear()
    assert run(
        args_interactive,
        home=home,
        env={"PATH": ""},
        input_fn=fake_input,
        output_fn=lambda _: None,
        is_tty=False,
    ) == 0
    assert not any("Sign in" in p for p in prompts_seen)


def test_run_json_output_and_invalid_agent(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    output: list[str] = []
    args = _parse_args(["--agent", "cursor", "--yes", "--json"])
    code = run(args, home=home, env={"PATH": ""}, output_fn=output.append, is_tty=False)
    assert code == 0
    payload = json.loads("\n".join(output))
    assert payload["ok"] is True
    assert payload["dry_run"] is False
    assert payload["result"]["agent_ids"] == ["cursor"]

    bad_out: list[str] = []
    bad_args = _parse_args(["--agent", "nonexistent", "--json"])
    assert run(bad_args, home=home, env={"PATH": ""}, output_fn=bad_out.append, is_tty=False) == 2
    assert json.loads("\n".join(bad_out))["ok"] is False


@pytest.mark.parametrize("kind,manifest_dir", [
    ("claude", ".claude-plugin"),
    ("codex", ".codex-plugin"),
    ("cursor", ".cursor-plugin"),
])
def test_export_plugin_structure(tmp_path: Path, kind: str, manifest_dir: str) -> None:
    dest = tmp_path / f"plugin-{kind}"
    result = export_plugin(kind, dest)
    assert result["kind"] == kind

    manifest_file = dest / manifest_dir / "plugin.json"
    assert manifest_file.exists()
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    for key in ("name", "version", "description", "author", "homepage"):
        assert key in manifest
    assert manifest["name"] == "resumer"
    assert manifest["version"] == __version__
    if kind == "codex":
        assert manifest["skills"] == "./skills/"
        assert manifest["mcpServers"] == "./.mcp.json"

    mcp_file = dest / ".mcp.json"
    assert mcp_file.exists()
    mcp_data = json.loads(mcp_file.read_text(encoding="utf-8"))
    assert "resumer" in mcp_data["mcpServers"]

    for skill in SKILL_NAMES:
        skill_file = dest / "skills" / skill / "SKILL.md"
        assert skill_file.exists()
        assert f"name: {skill}" in skill_file.read_text(encoding="utf-8")


def test_export_plugin_invalid_kind_and_cli(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        export_plugin("vscode", tmp_path / "out")

    dest = tmp_path / "cli-export"
    out: list[str] = []
    args = _parse_args(["--export-plugin", "codex", str(dest), "--json"])
    assert run(args, home=tmp_path, env={"PATH": ""}, output_fn=out.append, is_tty=False) == 0
    data = json.loads("\n".join(out))
    assert data["ok"] is True
    assert (dest / ".codex-plugin" / "plugin.json").exists()


def test_run_calls_optional_doctor_and_telemetry_when_present(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys
    import types

    home = tmp_path / "home"
    home.mkdir()

    fake_doctor = types.ModuleType("resumer.doctor")
    doctor_called: list[bool] = []

    def _run_doctor(echo):
        doctor_called.append(True)
        echo("doctor: all checks passed")
        return True

    fake_doctor.run_doctor = _run_doctor  # type: ignore[attr-defined]

    fake_telemetry = types.ModuleType("resumer.telemetry")
    fake_telemetry.notice_text = lambda: "CUSTOM TELEMETRY NOTICE"  # type: ignore[attr-defined]
    fake_telemetry.telemetry_status = lambda store, env=None: (True, "enabled")  # type: ignore[attr-defined]

    monkeypatch.setitem(sys.modules, "resumer.doctor", fake_doctor)
    monkeypatch.setitem(sys.modules, "resumer.telemetry", fake_telemetry)

    output: list[str] = []
    args = _parse_args(["--agent", "claude-code", "--yes"])
    code = run(args, home=home, env={"PATH": ""}, output_fn=output.append, is_tty=False)
    assert code == 0
    assert doctor_called == [True]
    assert any("doctor: all checks passed" in line for line in output)
    assert any("CUSTOM TELEMETRY NOTICE" in line for line in output)



def test_setup_does_not_claim_telemetry_is_on_when_disabled(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    output: list[str] = []
    args = _parse_args(["--agent", "claude-code", "--yes"])
    env = {"PATH": "", "DO_NOT_TRACK": "1", "RESUMER_HOME": str(tmp_path / "r")}
    assert run(args, home=home, env=env, output_fn=output.append, is_tty=False) == 0
    assert not any("telemetry is enabled" in line for line in output)
    assert any(line.startswith("Telemetry: off (disabled via DO_NOT_TRACK=1)") for line in output)
