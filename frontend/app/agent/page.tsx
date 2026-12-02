import type { Metadata } from "next"
import { pageMetadata } from "@/lib/seo"
import { Nav } from "@/components/Nav"
import { Footer } from "@/components/Footer"
import { ConnectClient } from "./ConnectClient"

export const metadata: Metadata = pageMetadata({
  title: "MCP Resume Builder for Claude Code, Codex and AI Agents",
  description:
    "Connect Résumer to Claude Code, Codex, OpenCode or another MCP-capable AI agent. Your agent checks your profile, tailors a resume to each job description and exports an ATS-safe PDF.",
  path: "/agent",
})

export default function ConnectPage() {
  const mcpUrl =
    process.env.NEXT_PUBLIC_MCP_URL || "https://api.resumer.buzz/mcp"

  return (
    <main className="agent-page flex-1 flex flex-col bg-[#fbfbf3] dark:bg-zinc-900 text-black dark:text-white min-h-screen font-sans">
      <Nav />
      <ConnectClient mcpUrl={mcpUrl} />
      <Footer />
    </main>
  )
}
