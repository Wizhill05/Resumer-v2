import type { Metadata } from "next"
import { ArrowUpRight, Check, GitBranch, Sparkles, Terminal } from "lucide-react"
import { AgentsHeader } from "@/components/agents/AgentsHeader"
import { QuickStartSwitcher } from "@/components/agents/QuickStartSwitcher"
import { AgenticLoopSection } from "@/components/agents/AgenticLoopSection"
import { SkillsAndInterfacesSection } from "@/components/agents/SkillsAndInterfacesSection"
import { SyncAndPrivacySection } from "@/components/agents/SyncAndPrivacySection"
import { FluidField } from "@/components/landing/FluidField"
import { Footer } from "@/components/Footer"
import { AGENTS_SITE_URL, ORGANIZATION_NODE, SITE_NAME, SITE_URL, jsonLd } from "@/lib/seo"

const AGENTS_TITLE = "resumer — Local-First Agentic Resume Builder (MCP & CLI)"
const AGENTS_DESCRIPTION =
  "Run Résumer locally with your coding agent's own model. One-command setup (uvx agent-resumer setup) for Claude Code, Codex, Cursor, OpenCode, and Antigravity — zero quota, deterministic ATS PDFs, and optional cloud sync."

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
        "Optional cloud sync and 5/day hosted fallback via --cloud",
      ],
      publisher: { "@id": `${SITE_URL}/#organization` },
    },
  ],
}

const VALUE_PILLS = [
  "Runs on your agent's own model",
  "Zero Resumer quota limits",
  "Full local git repo access",
  "Deterministic 1-page ATS PDFs",
  "Optional cloud sync",
] as const

export default function AgentsPage() {
  return (
    <main className="app-surface flex min-h-screen flex-1 flex-col overflow-x-clip text-ink">
      <script type="application/ld+json" dangerouslySetInnerHTML={jsonLd(structuredData)} />
      <AgentsHeader />

      {/* Hero + Quick-Start Switcher */}
      <section
        id="setup"
        aria-labelledby="agents-hero-heading"
        className="relative -mt-12 overflow-hidden border-b border-line bg-[var(--fluid-canvas)] pb-16 pt-24 sm:pb-20 sm:pt-32 md:-mt-16 md:pt-36"
      >
        <FluidField variant="banner" />

        <div className="relative mx-auto max-w-5xl px-4 sm:px-6">
          <div className="mx-auto max-w-3xl text-center">
            <div className="inline-flex flex-wrap items-center justify-center gap-2 rounded-full border border-[var(--fluid-ink)]/15 bg-white/55 px-3 py-1 font-mono text-[11px] font-bold uppercase tracking-[0.16em] text-[var(--fluid-ink-soft)] backdrop-blur-sm dark:border-white/15 dark:bg-black/35 dark:text-[#fff2ef]/90">
              <Terminal size={12} aria-hidden="true" />
              <span>local-first · stdio mcp · cli · 3 skills</span>
            </div>

            <h1
              id="agents-hero-heading"
              className="mt-5 text-balance text-4xl font-black leading-[1.04] tracking-[-0.04em] text-[var(--fluid-ink)] sm:text-5xl md:text-6xl"
            >
              Your coding agent builds the résumé. On your machine.
            </h1>

            <p className="mx-auto mt-5 max-w-2xl text-pretty text-base leading-relaxed text-[var(--fluid-ink-soft)] sm:text-lg dark:text-[#fff2ef]/85">
              <code className="font-mono font-bold text-[var(--fluid-ink)]">resumer</code> gives Claude Code, Codex, Cursor, OpenCode, and Antigravity a deterministic ATS résumé engine over stdio MCP and CLI — powered by your agent&apos;s own inference, with local repo access and zero quota.
            </p>

            <ul className="mt-6 flex flex-wrap items-center justify-center gap-x-4 gap-y-2 text-xs font-semibold text-[var(--fluid-ink)]/85">
              {VALUE_PILLS.map((pill) => (
                <li key={pill} className="inline-flex items-center gap-1.5">
                  <Check size={13} className="text-ember shrink-0" aria-hidden="true" />
                  <span>{pill}</span>
                </li>
              ))}
            </ul>
          </div>

          {/* Dual Quick-Start Switcher */}
          <div className="mx-auto mt-9 max-w-4xl">
            <QuickStartSwitcher />
          </div>

          <div className="mt-6 flex flex-wrap items-center justify-center gap-4 text-xs font-semibold text-[var(--fluid-ink-soft)] dark:text-[#fff2ef]/80">
            <span className="inline-flex items-center gap-1.5">
              <GitBranch size={13} aria-hidden="true" />
              Python 3.11+ · macOS, Linux, Windows
            </span>
            <span aria-hidden="true">·</span>
            <a
              href={`${SITE_URL}/try`}
              className="inline-flex items-center gap-1 underline underline-offset-4 hover:text-[var(--fluid-ink)]"
            >
              <Sparkles size={12} aria-hidden="true" />
              Prefer the browser? Try the web builder
              <ArrowUpRight size={12} aria-hidden="true" />
            </a>
          </div>
        </div>
      </section>

      <AgenticLoopSection />
      <SkillsAndInterfacesSection />
      <SyncAndPrivacySection />

      <Footer siteBaseUrl={SITE_URL} />
    </main>
  )
}
