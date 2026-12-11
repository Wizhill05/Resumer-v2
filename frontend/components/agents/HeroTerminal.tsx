"use client"

import { useEffect, useRef, useState } from "react"
import { AgentLogo } from "./AgentLogo"
import { AGENTS } from "./agents-data"

const PROMPT = "tailor my résumé to ./jobs/stripe-backend.md"

type LineKind = "tool" | "sub" | "model" | "warn" | "ok" | "done"

interface Line {
  kind: LineKind
  text: string
  meta?: string
}

const LINES: Line[] = [
  { kind: "tool", text: "resumer.start_brief", meta: "personal-classic" },
  { kind: "sub", text: "4 roles · 3 projects · 14 bullet slots" },
  { kind: "model", text: "writing draft.json", meta: "your model · 0 quota" },
  { kind: "tool", text: "resumer.evaluate_draft" },
  { kind: "warn", text: "experiences[0].bullets[1]  trailing_orphan" },
  { kind: "ok", text: "resumer.apply_revisions", meta: "ready" },
  { kind: "tool", text: "resumer.finalize_resume" },
  { kind: "sub", text: "~/.resumer/out/stripe-backend.pdf · 1 page" },
  { kind: "done", text: "One page. Every line traced to your profile." },
]

const TYPE_MS = 28
const LINE_MS = 420
const HOLD_MS = 2600

function usePrefersReducedMotion() {
  const [reduced, setReduced] = useState(false)
  useEffect(() => {
    const query = window.matchMedia("(prefers-reduced-motion: reduce)")
    const update = () => setReduced(query.matches)
    update()
    query.addEventListener("change", update)
    return () => query.removeEventListener("change", update)
  }, [])
  return reduced
}

export function HeroTerminal({ className = "" }: { className?: string }) {
  const rootRef = useRef<HTMLDivElement>(null)
  const reduced = usePrefersReducedMotion()
  const [visible, setVisible] = useState(false)
  const [agentIndex, setAgentIndex] = useState(0)
  // Start on a finished run so the first paint (and no-JS) shows the whole session, then loop.
  const [typed, setTyped] = useState(PROMPT.length)
  const [shown, setShown] = useState(LINES.length)

  // Only run the loop while the terminal is on screen (the mobile copy is display:none on desktop and vice versa).
  useEffect(() => {
    const node = rootRef.current
    if (!node) return
    const observer = new IntersectionObserver(([entry]) => setVisible(entry.isIntersecting), { threshold: 0.2 })
    observer.observe(node)
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    if (reduced || !visible) return
    let timer: number
    if (typed < PROMPT.length) {
      timer = window.setTimeout(() => setTyped((t) => t + 1), typed === 0 ? 500 : TYPE_MS)
    } else if (shown < LINES.length) {
      timer = window.setTimeout(() => setShown((s) => s + 1), shown === 0 ? 380 : LINE_MS)
    } else {
      timer = window.setTimeout(() => {
        setAgentIndex((i) => (i + 1) % AGENTS.length)
        setTyped(0)
        setShown(0)
      }, HOLD_MS)
    }
    return () => window.clearTimeout(timer)
  }, [reduced, visible, typed, shown])

  const agent = AGENTS[agentIndex]
  const promptText = reduced ? PROMPT : PROMPT.slice(0, typed)
  const linesShown = reduced ? LINES.length : shown
  const typing = !reduced && typed < PROMPT.length

  return (
    <div
      ref={rootRef}
      className={`ag-terminal relative w-full overflow-hidden text-left ${className}`}
      role="img"
      aria-label={`Demo: ${agent.label} calls the Résumer MCP tools to tailor a résumé to a job description and writes a one-page PDF.`}
    >
      <div className="flex items-center gap-3 border-b border-white/[0.07] px-4 py-3">
        <span className="flex gap-1.5" aria-hidden="true">
          <span className="size-2.5 rounded-full bg-white/15" />
          <span className="size-2.5 rounded-full bg-white/15" />
          <span className="size-2.5 rounded-full bg-white/15" />
        </span>
        <span key={agent.id} className="ag-swap flex min-w-0 items-center gap-2 font-mono text-[11px] text-white/60">
          <AgentLogo agent={agent} size={13} />
          <span className="truncate">{agent.bin} — ~/code</span>
        </span>
      </div>

      <div aria-hidden="true" className="px-4 pb-5 pt-4 font-mono text-[11.5px] leading-[1.75] sm:px-5 sm:text-[12.5px]">
        <p className="text-white/90">
          <span className="text-[var(--ag-term-ember)]">›</span> {promptText}
          {typing && <span className="ag-caret" />}
        </p>
        <div className="mt-2 space-y-px">
          {LINES.map((line, i) => (
            <TerminalLine key={i} line={line} visible={i < linesShown} />
          ))}
        </div>
      </div>
    </div>
  )
}

function TerminalLine({ line, visible }: { line: Line; visible: boolean }) {
  const base = `flex items-baseline gap-2 whitespace-nowrap transition-[opacity,transform] duration-300 ${
    visible ? "opacity-100 translate-y-0" : "opacity-0 translate-y-1"
  }`

  if (line.kind === "sub" || line.kind === "warn") {
    return (
      <p className={`${base} pl-4 text-white/45`}>
        <span className="text-white/25">└</span>
        {line.kind === "warn" && <span className="text-[var(--ag-term-amber)]">1 issue</span>}
        <span className="truncate">{line.text}</span>
      </p>
    )
  }

  if (line.kind === "done") {
    return (
      <p className={`${base} mt-2 text-[var(--ag-term-green)]`}>
        <span>✓</span>
        <span className="truncate">{line.text}</span>
      </p>
    )
  }

  const dot =
    line.kind === "model" ? "text-white/40" : line.kind === "ok" ? "text-[var(--ag-term-green)]" : "text-[var(--ag-term-ember)]"

  return (
    <p className={`${base} text-white/85`}>
      <span className={dot}>●</span>
      <span className={line.kind === "model" ? "text-white/55 italic" : ""}>{line.text}</span>
      {line.meta && (
        <span className={`ml-auto truncate pl-3 text-[10.5px] ${line.kind === "ok" ? "text-[var(--ag-term-green)]" : "text-white/35"}`}>
          {line.meta}
        </span>
      )}
    </p>
  )
}
