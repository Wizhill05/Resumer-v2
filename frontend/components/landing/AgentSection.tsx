import { ArrowUpRight } from "lucide-react"
import { AgentLogo } from "@/components/agents/AgentLogo"
import { AGENTS } from "@/components/agents/agents-data"
import { AGENTS_SITE_URL } from "@/lib/seo"

/**
 * Small "how your agent works with RéSUMER" section for the landing page.
 * Placed after the StoryJourney / StoryTransformation block.
 */
export function AgentSection() {
  return (
    <section
      aria-labelledby="agent-section-heading"
      className="relative overflow-hidden border-y border-zinc-200 px-5 py-16 sm:py-20 dark:border-zinc-800"
    >
      <div className="mx-auto max-w-3xl text-center">
        <p className="text-xs font-mono font-bold uppercase tracking-widest text-[var(--fluid-ink-soft)] dark:text-zinc-400">
          Or let your agent do it locally
        </p>
        <h2
          id="agent-section-heading"
          className="mt-4 text-balance text-3xl font-black leading-[1.12] tracking-tight text-[var(--fluid-ink)] sm:text-4xl dark:text-zinc-50"
        >
          How your agent works with RéSUMER
        </h2>
        <ul
          className="mt-5 flex items-center justify-center gap-3 text-[var(--fluid-ink)] dark:text-zinc-50"
          aria-label="Works with Claude Code, Codex, Cursor, OpenCode and Antigravity"
        >
          {AGENTS.map((agent) => (
            <li key={agent.id} title={agent.label}>
              <AgentLogo agent={agent} size={20} />
              <span className="sr-only">{agent.label}</span>
            </li>
          ))}
        </ul>
        <p className="mx-auto mt-5 max-w-xl text-sm leading-relaxed text-[var(--fluid-ink-soft)] sm:text-base dark:text-zinc-300">
          Run <code className="font-mono font-semibold">uvx agent-resumer setup</code> once. Your coding agent uses its own model over local stdio MCP with full access to your repos and zero quota — while Résumer enforces 1-page ATS layout, orphan checks, and optional cloud sync.
        </p>
        <div className="mt-8">
          <a
            href={AGENTS_SITE_URL}
            className="group inline-flex items-center gap-2 border border-[var(--fluid-ink)]/25 bg-white/40 px-4 py-2 text-sm font-semibold text-[var(--fluid-ink)] backdrop-blur-sm transition-colors hover:border-[var(--fluid-ink)]/50 hover:bg-white/70 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--fluid-ink)] dark:border-white/25 dark:bg-white/5 dark:text-zinc-50 dark:hover:border-white/50 dark:hover:bg-white/10 dark:focus-visible:outline-white"
          >
            <span>Explore agents.resumer.buzz</span>
            <ArrowUpRight
              size={14}
              className="transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5"
            />
          </a>
        </div>
      </div>
    </section>
  )
}
