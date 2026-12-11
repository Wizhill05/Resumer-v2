import type { Metadata } from "next"
import { pageMetadata } from "@/lib/seo"
import { SessionNav } from "@/components/SessionNav"
import { Footer } from "@/components/Footer"
import { ConnectClient } from "./ConnectClient"

export const metadata: Metadata = pageMetadata({
  title: "Résumer MCP Server for ChatGPT, Claude and AI Agents",
  description:
    "Connect ChatGPT, Claude or any MCP client to Résumer's hosted MCP server. It reads your profile, tailors a resume to each job description and exports an ATS-safe PDF.",
  path: "/mcp",
})

export default function McpPage() {
  const mcpUrl =
    process.env.NEXT_PUBLIC_MCP_URL || "https://api.resumer.buzz/mcp"

  return (
    <main className="flex-1 flex flex-col bg-[#fbfbf3] dark:bg-zinc-900 text-black dark:text-white min-h-screen font-sans">
      <SessionNav />
      <ConnectClient mcpUrl={mcpUrl} />
      <Footer />
    </main>
  )
}
