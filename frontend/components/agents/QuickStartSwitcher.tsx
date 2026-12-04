"use client"

import { useState } from "react"
import { Check, Copy, ShieldCheck, Terminal, Bot, Wrench, FolderCog } from "lucide-react"

export type AgentId = "claude-code" | "codex" | "cursor" | "opencode" | "antigravity"

interface AgentOption {
  id: AgentId
  label: string
  mcpConfigPath: string
  skillsPath: string
  formatNote: string
}

const AGENT_OPTIONS: AgentOption[] = [
  {
    id: "claude-code",
    label: "Claude Code",
    mcpConfigPath: "~/.claude.json",
    skillsPath: "~/.claude/skills",
    formatNote: "mcpServers.resumer (stdio)",
  },
  {
    id: "codex",
    label: "Codex",
    mcpConfigPath: "~/.codex/config.toml",
    skillsPath: "~/.agents/skills",
    formatNote: "[mcp_servers.resumer]",
  },
  {
    id: "cursor",
    label: "Cursor",
    mcpConfigPath: "~/.cursor/mcp.json",
    skillsPath: "~/.agents/skills",
    formatNote: "mcpServers.resumer",
  },
  {
    id: "opencode",
    label: "OpenCode",
    mcpConfigPath: "~/.config/opencode/opencode.json",
    skillsPath: "~/.agents/skills",
    formatNote: "mcp.resumer (local)",
  },
  {
    id: "antigravity",
    label: "Antigravity",
    mcpConfigPath: "~/.gemini/config/mcp_config.json",
    skillsPath: "~/.gemini/config/skills",
    formatNote: "mcpServers.resumer",
  },
]

function buildAgentPrompt(agent: AgentOption): string {
  return `Install and configure the local resumer MCP server and skills for ${agent.label} only by running:\n\nuvx agent-resumer setup --agent ${agent.id} --yes && uvx agent-resumer doctor\n\nKeep the setup scoped strictly to ${agent.label} (do not modify any other agent's config files). Report any resumer doctor warnings, then confirm when you're ready to build or tailor my résumé.`
}

function CopyButton({
  value,
  label = "Copy",
  copiedLabel = "Copied",
  className = "",
}: {
  value: string
  label?: string
  copiedLabel?: string
  className?: string
}) {
  const [status, setStatus] = useState<"idle" | "copied" | "error">("idle")

  const handleCopy = async () => {
    let ok = false
    if (window.isSecureContext && navigator.clipboard?.writeText) {
      try {
        await navigator.clipboard.writeText(value)
        ok = true
      } catch {
        ok = false
      }
    }
    if (!ok) {
      const textarea = document.createElement("textarea")
      textarea.value = value
      textarea.readOnly = true
      textarea.style.cssText = "position:fixed;top:0;left:0;width:1px;height:1px;opacity:0"
      document.body.appendChild(textarea)
      try {
        textarea.focus({ preventScroll: true })
        textarea.select()
        textarea.setSelectionRange(0, textarea.value.length)
        ok = document.execCommand("copy")
      } catch {
        ok = false
      } finally {
        textarea.remove()
      }
    }
    setStatus(ok ? "copied" : "error")
    if (ok) {
      setTimeout(() => setStatus("idle"), 2000)
    }
  }

  return (
    <button
      type="button"
      onClick={handleCopy}
      className={`inline-flex shrink-0 cursor-pointer items-center gap-1.5 rounded border px-2.5 py-1.5 font-mono text-xs font-semibold transition-colors ${
        status === "copied"
          ? "border-ok/50 bg-ok/10 text-ok"
          : "border-line-strong bg-paper text-ink hover:border-ember/50 hover:text-ember"
      } ${className}`}
    >
      {status === "copied" ? <Check size={13} aria-hidden="true" /> : <Copy size={13} aria-hidden="true" />}
      <span>{status === "copied" ? copiedLabel : status === "error" ? "Copy failed" : label}</span>
    </button>
  )
}

export function QuickStartSwitcher() {
  const [activeTab, setActiveTab] = useState<"terminal" | "agent">("terminal")
  const [selectedAgent, setSelectedAgent] = useState<AgentId>("claude-code")

  const currentAgent = AGENT_OPTIONS.find((a) => a.id === selectedAgent) ?? AGENT_OPTIONS[0]
  const agentPrompt = buildAgentPrompt(currentAgent)

  return (
    <div className="soft-card overflow-hidden border-line-strong bg-paper/95 backdrop-blur-md">
      {/* Mode Switcher Tabs */}
      <div
        role="tablist"
        aria-label="Quick-start installation method"
        className="grid grid-cols-1 border-b border-line bg-app/60 sm:grid-cols-2"
      >
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "terminal"}
          onClick={() => setActiveTab("terminal")}
          className={`flex cursor-pointer items-center justify-center gap-2 border-b px-4 py-3.5 text-left text-xs font-bold tracking-wide transition-colors sm:border-b-0 sm:border-r ${
            activeTab === "terminal"
              ? "border-line bg-paper text-ink shadow-[inset_0_-2px_0_0_var(--ember)]"
              : "border-line text-ink-muted hover:text-ink"
          }`}
        >
          <Terminal size={15} className={activeTab === "terminal" ? "text-ember" : ""} aria-hidden="true" />
          <span>Terminal Setup</span>
          <span className="rounded bg-ember-tint px-1.5 py-0.5 font-mono text-[10px] font-bold text-ember">
            recommended
          </span>
        </button>

        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "agent"}
          onClick={() => setActiveTab("agent")}
          className={`flex cursor-pointer items-center justify-center gap-2 px-4 py-3.5 text-left text-xs font-bold tracking-wide transition-colors ${
            activeTab === "agent"
              ? "bg-paper text-ink shadow-[inset_0_-2px_0_0_var(--ember)]"
              : "text-ink-muted hover:text-ink"
          }`}
        >
          <Bot size={15} className={activeTab === "agent" ? "text-ember" : ""} aria-hidden="true" />
          <span>Paste Into Your Agent</span>
          <span className="rounded border border-line px-1.5 py-0.5 font-mono text-[10px] font-semibold text-ink-muted">
            single-agent
          </span>
        </button>
      </div>

      {activeTab === "terminal" ? (
        <div role="tabpanel" className="p-5 sm:p-6">
          <div className="flex flex-col gap-3">
            {/* Primary uvx command */}
            <div className="flex flex-col justify-between gap-3 rounded-md border border-line-strong bg-zinc-950 p-3.5 text-zinc-100 sm:flex-row sm:items-center sm:px-4 sm:py-3.5 dark:bg-black/70">
              <div className="flex min-w-0 items-center gap-2.5 font-mono text-sm sm:text-[15px]">
                <span className="select-none text-ember" aria-hidden="true">$</span>
                <code className="overflow-x-auto whitespace-nowrap font-semibold">
                  uvx agent-resumer setup
                </code>
              </div>
              <CopyButton
                value="uvx agent-resumer setup"
                label="Copy command"
                className="self-end border-zinc-700 bg-zinc-900 text-zinc-100 hover:border-ember hover:text-white sm:self-auto"
              />
            </div>

            {/* Alternative pipx command */}
            <div className="flex flex-col justify-between gap-2.5 rounded-md border border-line bg-app/70 px-3.5 py-2.5 sm:flex-row sm:items-center">
              <div className="flex min-w-0 flex-wrap items-center gap-2 font-mono text-xs text-ink-muted">
                <span className="font-sans text-[11px] font-semibold uppercase tracking-wider text-ink-faint">
                  Or via pipx:
                </span>
                <code className="overflow-x-auto whitespace-nowrap font-semibold text-ink">
                  pipx install agent-resumer &amp;&amp; resumer setup
                </code>
              </div>
              <CopyButton value="pipx install agent-resumer && resumer setup" label="Copy" />
            </div>
          </div>

          <div className="mt-5 grid grid-cols-1 gap-3 border-t border-line pt-4 text-xs sm:grid-cols-3">
            <div className="flex items-start gap-2.5">
              <FolderCog size={15} className="mt-0.5 shrink-0 text-ember" aria-hidden="true" />
              <div>
                <p className="font-bold text-ink">Interactive agent picker</p>
                <p className="mt-0.5 leading-relaxed text-ink-muted">
                  Auto-detects installed agents with <code className="font-mono">[x]</code> preselected; toggle with numbers or <code className="font-mono">a</code>.
                </p>
              </div>
            </div>
            <div className="flex items-start gap-2.5">
              <ShieldCheck size={15} className="mt-0.5 shrink-0 text-ember" aria-hidden="true" />
              <div>
                <p className="font-bold text-ink">Automatic config backups</p>
                <p className="mt-0.5 leading-relaxed text-ink-muted">
                  Snapshots existing files to <code className="font-mono">.resumer.backup</code> first. Re-runnable and cleanly reversible via <code className="font-mono">--uninstall</code>.
                </p>
              </div>
            </div>
            <div className="flex items-start gap-2.5">
              <Wrench size={15} className="mt-0.5 shrink-0 text-ember" aria-hidden="true" />
              <div>
                <p className="font-bold text-ink">Runs <code className="font-mono">resumer doctor</code></p>
                <p className="mt-0.5 leading-relaxed text-ink-muted">
                  Checks WeasyPrint, Pango/Cairo, <code className="font-mono">pypdfium2</code>, system fonts, and <code className="font-mono">~/.resumer/</code> before you start.
                </p>
              </div>
            </div>
          </div>
        </div>
      ) : (
        <div role="tabpanel" className="p-5 sm:p-6">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs font-semibold text-ink-muted">
              1. Pick your agent (installs strictly for that agent only):
            </p>
          </div>

          <div className="mt-2.5 flex flex-wrap gap-1.5" role="radiogroup" aria-label="Select coding agent">
            {AGENT_OPTIONS.map((agent) => {
              const selected = agent.id === selectedAgent
              return (
                <button
                  key={agent.id}
                  type="button"
                  role="radio"
                  aria-checked={selected}
                  onClick={() => setSelectedAgent(agent.id)}
                  className={`cursor-pointer rounded border px-3 py-1.5 text-xs font-bold transition-colors ${
                    selected
                      ? "border-ember bg-ember text-white"
                      : "border-line-strong bg-app/70 text-ink hover:border-ember/50"
                  }`}
                >
                  {agent.label}
                </button>
              )
            })}
          </div>

          <div className="mt-4 rounded-md border border-line-strong bg-zinc-950 p-4 text-zinc-100 dark:bg-black/70">
            <div className="flex items-center justify-between gap-3 border-b border-zinc-800 pb-2.5">
              <span className="font-mono text-[11px] uppercase tracking-wider text-zinc-400">
                Prompt for {currentAgent.label} (--agent {currentAgent.id})
              </span>
              <CopyButton
                value={agentPrompt}
                label="Copy prompt"
                className="border-zinc-700 bg-zinc-900 text-zinc-100 hover:border-ember hover:text-white"
              />
            </div>
            <pre className="mt-3 whitespace-pre-wrap break-words font-mono text-xs leading-relaxed text-zinc-100 sm:text-[13px]">
              {agentPrompt}
            </pre>
          </div>

          <div className="mt-4 flex flex-col gap-2 rounded-md border border-line bg-app/70 px-3.5 py-2.5 text-xs text-ink-muted sm:flex-row sm:items-center sm:justify-between">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[11px]">
              <span>
                Config: <strong className="text-ink">{currentAgent.mcpConfigPath}</strong>
              </span>
              <span aria-hidden="true" className="text-ink-faint">·</span>
              <span>
                Skills: <strong className="text-ink">{currentAgent.skillsPath}</strong>
              </span>
              <span aria-hidden="true" className="text-ink-faint">·</span>
              <span>{currentAgent.formatNote}</span>
            </div>
            <span className="shrink-0 font-semibold text-ink-soft">
              Touches {currentAgent.label} only
            </span>
          </div>
        </div>
      )}
    </div>
  )
}
