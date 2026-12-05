# agent-resumer

Local-first, agent-first résumé tailoring engine, CLI, and stdio MCP server.

## Install & Setup

Run the interactive setup wizard to connect `resumer` to your coding agents (Claude Code, Codex, Cursor, OpenCode, Antigravity) and install the bundled skills:

```bash
uvx agent-resumer setup
```

Or install permanently with `pipx`:

```bash
pipx install agent-resumer
resumer setup
```

To configure a single agent non-interactively (touching only that agent's config and skills directory):

```bash
uvx agent-resumer setup --agent claude-code --yes
```

## What It Does

- Stores your canonical profile and tailored résumés locally in `~/.resumer` (override with `$RESUMER_HOME`).
- Exposes a local stdio MCP server (`resumer mcp`) plus three bundled agent skills (`resumer-tailor`, `resumer-profile-builder`, `resumer-review`).
- Is the local half of Résumer's MCP story. Web connectors (ChatGPT, claude.ai) that cannot launch a local process keep using the hosted MCP at `https://api.resumer.buzz/mcp`; the two run side by side.
- Evaluates drafts, checks layout/orphan constraints, and renders publication-ready PDFs and PNG previews deterministically on your machine.
- Supports BYOK generation (`--model provider:model`) and optional cloud sync / hosted generation (`resumer login`, `resumer sync`, `resumer generate --cloud`).

## Key Commands

```bash
resumer setup [--agent NAME]... [--yes] [--dry-run] [--uninstall] [--export-plugin {claude,codex,cursor} DIR]
resumer doctor
resumer mcp
resumer profile show | export [-o file] | import <file.json|resume.pdf> | edit
resumer templates
resumer brief --jd <file|-|text> [--template T] [--mode proper|larp|super_larp]
resumer check <draft.json> [--generation ID]
resumer render <draft.json|resume.json> -o out.pdf [--png]
resumer generate --jd <file|-|text> [--model provider:model] [--cloud] [-o out.pdf]
resumer generations [list|show ID|open ID]
resumer login [--no-browser] | logout | whoami
resumer sync [status|push|pull] [--prefer local|remote]
resumer telemetry on|off|status
```

Every command accepts `--json` for machine-readable output.

## Privacy & Telemetry

`resumer` collects minimal, allowlist-only anonymous usage telemetry (command/tool name, success boolean, error code, duration, OS/Python/CLI version, and anonymous install ID). It **never** sends résumé text, profile fields, job descriptions, names, emails, file paths, or prompts.

Disable telemetry at any time with:

```bash
resumer telemetry off
```

Or set `RESUMER_TELEMETRY=0` or `DO_NOT_TRACK=1` in your environment.
