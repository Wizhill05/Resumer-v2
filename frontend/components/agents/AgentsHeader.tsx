"use client"

import { useSyncExternalStore } from "react"
import Link from "next/link"
import { useTheme } from "next-themes"
import { ArrowUpRight, Moon, Sun, Terminal } from "lucide-react"
import { GithubMark } from "@/components/icons/GithubMark"
import { SITE_URL } from "@/lib/seo"

const emptySubscribe = () => () => {}

export function AgentsHeader() {
  const { setTheme, resolvedTheme } = useTheme()
  const mounted = useSyncExternalStore(
    emptySubscribe,
    () => true,
    () => false,
  )

  const toggleTheme = () => {
    setTheme(resolvedTheme === "dark" ? "light" : "dark")
  }

  return (
    <header className="sticky top-0 z-50 px-0 pointer-events-none md:top-4 md:px-6">
      <div className="pointer-events-auto mx-auto flex h-12 max-w-6xl items-center justify-between border-b border-black/10 bg-white/80 px-4 backdrop-blur-xl md:border md:border-black/10 md:shadow-[0_18px_50px_-24px_rgba(74,32,4,0.35)] dark:border-white/10 dark:bg-[#161211]/80">
        <div className="flex items-center gap-2.5 min-w-0">
          <a
            href={SITE_URL}
            className="text-base font-black tracking-tight text-ink hover:opacity-80 transition-opacity"
          >
            R<span className="normal-case">é</span>SUMER
          </a>
          <span className="text-ink-faint select-none" aria-hidden="true">/</span>
          <Link
            href="/"
            className="inline-flex items-center gap-1.5 rounded border border-line bg-ember-tint/70 px-2 py-0.5 font-mono text-[11px] font-bold tracking-tight text-ember"
          >
            <Terminal size={11} aria-hidden="true" />
            <span>agents</span>
          </Link>
        </div>

        <nav
          aria-label="Agents page sections"
          className="hidden items-center gap-1 text-xs font-semibold text-ink-muted md:flex"
        >
          <a href="#setup" className="px-2.5 py-1.5 transition-colors hover:text-ink">
            Setup
          </a>
          <a href="#workflow" className="px-2.5 py-1.5 transition-colors hover:text-ink">
            Workflow
          </a>
          <a href="#skills-cli" className="px-2.5 py-1.5 transition-colors hover:text-ink">
            Skills &amp; CLI
          </a>
          <a href="#sync-privacy" className="px-2.5 py-1.5 transition-colors hover:text-ink">
            Sync &amp; Privacy
          </a>
        </nav>

        <div className="flex items-center gap-2 sm:gap-3">
          <a
            href={`${SITE_URL}/try`}
            className="inline-flex items-center gap-1 rounded border border-line-strong bg-paper/80 px-2.5 py-1 text-xs font-semibold text-ink transition-colors hover:border-ember/50 hover:text-ember"
          >
            <span>Web editor</span>
            <ArrowUpRight size={12} aria-hidden="true" />
          </a>
          <a
            href="https://github.com/Wizhill05/Resumer-v2"
            target="_blank"
            rel="noopener noreferrer"
            aria-label="Résumer on GitHub"
            className="hidden h-8 w-8 items-center justify-center rounded border border-line text-ink-muted transition-colors hover:border-line-strong hover:text-ink sm:inline-flex"
          >
            <GithubMark size={14} />
          </a>
          <button
            type="button"
            onClick={toggleTheme}
            aria-label="Toggle dark mode"
            className="inline-flex h-8 w-8 cursor-pointer items-center justify-center rounded border border-line text-ink-muted transition-colors hover:border-line-strong hover:text-ink"
          >
            {mounted && resolvedTheme === "dark" ? <Sun size={15} /> : <Moon size={15} />}
          </button>
        </div>
      </div>
    </header>
  )
}
