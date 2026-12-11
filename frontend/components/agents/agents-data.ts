export type AgentId = "claude-code" | "codex" | "cursor" | "opencode" | "antigravity"

export interface AgentInfo {
  id: AgentId
  label: string
  /** Short name the agent's binary goes by, shown in the demo terminal. */
  bin: string
  /** One-colour mark, drawn as a mask in the text colour. */
  icon: string
}

export const AGENTS: AgentInfo[] = [
  { id: "claude-code", label: "Claude Code", bin: "claude", icon: "/agents/marks/claude-icon.svg" },
  { id: "codex", label: "Codex", bin: "codex", icon: "/agents/marks/openai-icon.svg" },
  { id: "cursor", label: "Cursor", bin: "cursor-agent", icon: "/agents/marks/cursor.svg" },
  { id: "opencode", label: "OpenCode", bin: "opencode", icon: "/agents/marks/opencode.svg" },
  { id: "antigravity", label: "Antigravity", bin: "antigravity", icon: "/agents/marks/antigravity.svg" },
]

export const INSTALL_COMMAND = "uvx agent-resumer setup"
export const HOSTED_MCP_URL = process.env.NEXT_PUBLIC_MCP_URL || "https://api.resumer.buzz/mcp"
export const GITHUB_URL = "https://github.com/Wizhill05/resumer-v2"

// Short on purpose: `setup --yes` configures the agent, runs doctor and prints
// the agent's next steps itself (AGENT_NEXT_STEPS in packages/resumer setup.py).
export const AGENT_PROMPT = "Install Résumer for yourself: run uvx agent-resumer setup --yes and follow what it prints."
