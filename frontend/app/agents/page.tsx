import type { Metadata } from "next"
import { JetBrains_Mono } from "next/font/google"
import { SessionNav } from "@/components/SessionNav"
import {
  AgentsHero,
  CliSection,
  DemoSection,
  LoopSection,
  ModesSection,
  StepsSection,
} from "@/components/agents/AgentsSections"
import { Footer } from "@/components/Footer"
import { AGENTS_SITE_URL, ORGANIZATION_NODE, SITE_NAME, SITE_URL, jsonLd } from "@/lib/seo"

const mono = JetBrains_Mono({
  subsets: ["latin"],
  variable: "--font-ag-mono",
  display: "swap",
})

const AGENTS_TITLE = "Let your agent create your resume — Résumer CLI and MCP for Claude Code, Codex and Cursor"
const AGENTS_DESCRIPTION =
  "A CLI and MCP server that lets Claude Code, Codex, Cursor, OpenCode and Antigravity write your résumé with their own model. One command to install, or connect the hosted MCP with no install."

const AGENTS_OG_IMAGE = {
  url: `${AGENTS_SITE_URL}/opengraph-image`,
  width: 1200,
  height: 630,
  alt: "resumer — Local-first agentic resume builder for Claude Code, Codex, Cursor, OpenCode, and Antigravity",
}

export const metadata: Metadata = {
  title: { absolute: AGENTS_TITLE },
  description: AGENTS_DESCRIPTION,
  alternates: { canonical: AGENTS_SITE_URL },
  openGraph: {
    title: AGENTS_TITLE,
    description: AGENTS_DESCRIPTION,
    url: AGENTS_SITE_URL,
    siteName: `${SITE_NAME} Agents`,
    locale: "en_US",
    type: "website",
    images: [AGENTS_OG_IMAGE],
  },
  twitter: {
    card: "summary_large_image",
    title: AGENTS_TITLE,
    description: AGENTS_DESCRIPTION,
    images: [AGENTS_OG_IMAGE],
  },
}

const structuredData = {
  "@context": "https://schema.org",
  "@graph": [
    ORGANIZATION_NODE,
    {
      "@type": "SoftwareApplication",
      "@id": `${AGENTS_SITE_URL}/#software`,
      name: "resumer",
      url: AGENTS_SITE_URL,
      applicationCategory: "DeveloperApplication",
      operatingSystem: "macOS, Linux, Windows",
      softwareVersion: "0.1.0",
      description: AGENTS_DESCRIPTION,
      offers: { "@type": "Offer", price: "0", priceCurrency: "USD" },
      featureList: [
        "Local stdio MCP server (resumer mcp)",
        "One-command multi-agent installer (uvx agent-resumer setup)",
        "Bundled skills: resumer-tailor, resumer-profile-builder, resumer-review",
        "Deterministic layout evaluation, orphan detection, and PNG preview",
        "Hosted remote MCP with OAuth for ChatGPT and claude.ai",
        "Optional cloud sync and hosted generation via --cloud",
      ],
      publisher: { "@id": `${SITE_URL}/#organization` },
    },
  ],
}

export default function AgentsPage() {
  return (
    <main
      className={`${mono.variable} agents-page flex min-h-screen flex-1 flex-col overflow-x-clip bg-[#fbfbf3] text-ink dark:bg-zinc-900 [--font-mono:var(--font-ag-mono),ui-monospace,monospace]`}
    >
      <script type="application/ld+json" dangerouslySetInnerHTML={jsonLd(structuredData)} />
      <SessionNav />
      <AgentsHero />
      <DemoSection />
      <StepsSection />
      <ModesSection />
      <LoopSection />
      <CliSection />
      <Footer siteBaseUrl={SITE_URL} />
    </main>
  )
}
