import { ArrowUpRight } from "lucide-react"
import { FluidField } from "@/components/landing/FluidField"
import { SITE_URL } from "@/lib/seo"
import { AgentLogo } from "./AgentLogo"
import { AgentPrompt } from "./AgentPrompt"
import { CopyButton } from "./CopyButton"
import { HeroTerminal } from "./HeroTerminal"
import { AGENTS, HOSTED_MCP_URL, INSTALL_COMMAND } from "./agents-data"

const textLink =
  "ag-link group inline-flex items-center gap-1 font-semibold text-ink transition-colors hover:text-ember"

function Arrow({ size = 14 }: { size?: number }) {
  return (
    <ArrowUpRight
      size={size}
      aria-hidden="true"
      className="shrink-0 transition-transform group-hover:-translate-y-0.5 group-hover:translate-x-0.5"
    />
  )
}

function rise(delay: number) {
  return { "--d": `${delay}ms` } as React.CSSProperties
}

/** A shell command: the only place on the page that uses a monospace face. */
function Command({ value, className = "" }: { value: string; className?: string }) {
  return (
    <div className={`ag-command flex items-center gap-2 py-1 pl-3.5 pr-1 ${className}`}>
      <code className="min-w-0 flex-1 overflow-x-auto whitespace-nowrap py-1.5 font-mono text-[13px]">
        <span className="select-none opacity-50">$ </span>
        {value}
      </code>
      <CopyButton value={value} label={`Copy ${value}`} className="ag-copy-soft size-9" />
    </div>
  )
}

/* ------------------------------------------------------------------ hero */

/**
 * Built on the /mcp page's `.agent-hero` so the height, padding, fluid field and
 * title scale match it exactly. Phones get /mcp's half-screen centred hero;
 * desktop adds the demo terminal beside the copy.
 */
export function AgentsHero() {
  return (
    <div className="-mt-11">
      <section id="top" aria-labelledby="agents-hero-heading" className="agent-hero ag-hero">
        <FluidField className="agent-field" sheen={false} />
        <div className="ag-hero-grid">
          <div className="ag-hero-copy">
            <h1 id="agents-hero-heading" className="ag-rise" style={rise(0)}>
              Let your agent create your resume
            </h1>

            <ul className="ag-rise ag-marks" aria-label="Works with" style={rise(80)}>
              {AGENTS.map((agent) => (
                <li key={agent.id} title={agent.label}>
                  <AgentLogo agent={agent} size={18} />
                  <span className="sr-only">{agent.label}</span>
                </li>
              ))}
            </ul>

            <AgentPrompt className="ag-rise ag-hero-prompt" style={rise(160)} />
          </div>

          <div className="ag-rise hidden lg:block" style={rise(320)}>
            <HeroTerminal />
          </div>
        </div>
      </section>
    </div>
  )
}

/* ------------------------------------------------------------------ demo (phones) */

export function DemoSection() {
  return (
    <section aria-label="Demo session" className="px-5 pt-12 sm:px-8 lg:hidden">
      <HeroTerminal className="mx-auto max-w-xl" />
    </section>
  )
}

/* ------------------------------------------------------------------ steps */

const STEPS = [
  {
    title: "Paste the prompt",
    body: "Your agent installs Résumer for itself, checks the setup and loads the tools.",
  },
  {
    title: "Hand over your history",
    body: "Give it an old résumé and the repos it may read. Your profile stays on your machine.",
  },
  {
    title: "Send a job post",
    body: "You get a one-page PDF back, with every line checked against your profile.",
  },
] as const

export function StepsSection() {
  return (
    <section id="how" aria-labelledby="steps-heading" className="ag-section">
      <div className="ag-wrap grid gap-10 lg:grid-cols-[0.9fr_1.1fr] lg:gap-20">
        <div>
          <h2 id="steps-heading" className="ag-h2">
            Three steps, then just ask
          </h2>
          <p className="ag-lede mt-3">Works the same in a terminal agent or an editor.</p>
          <div className="mt-8 hidden lg:block">
            <p className="text-sm text-ink-muted">Rather type it yourself?</p>
            <Command value={INSTALL_COMMAND} className="ag-command-plain mt-2 max-w-sm" />
          </div>
        </div>

        <ol className="grid gap-8">
          {STEPS.map((step, i) => (
            <li key={step.title} className="flex gap-5 sm:gap-7">
              <span className="ag-numeral" aria-hidden="true">
                0{i + 1}
              </span>
              <div className="border-l border-line pl-5 sm:pl-7">
                <h3 className="text-lg font-bold tracking-tight">{step.title}</h3>
                <p className="mt-1.5 max-w-md leading-relaxed text-ink-soft">{step.body}</p>
              </div>
            </li>
          ))}
        </ol>

        <div className="lg:hidden">
          <p className="text-sm text-ink-muted">Rather type it yourself?</p>
          <Command value={INSTALL_COMMAND} className="ag-command-plain mt-2" />
        </div>
      </div>
    </section>
  )
}

/* ------------------------------------------------------------------ modes */

export function ModesSection() {
  return (
    <section id="modes" aria-labelledby="modes-heading" className="ag-section border-t border-line">
      <div className="ag-wrap">
        <h2 id="modes-heading" className="ag-h2">
          On your machine, or on ours
        </h2>
        <p className="ag-lede mt-3">Both talk to the same profile once you sign in.</p>

        <div className="mt-10 grid border-y border-line md:grid-cols-2">
          <div className="py-8 md:pr-12">
            <h3 className="text-xl font-bold tracking-tight">Local CLI</h3>
            <p className="mt-2 max-w-md leading-relaxed text-ink-soft">
              Your agent&apos;s own model writes the résumé, so nothing counts against a Résumer limit. Your data
              stays in a folder on your computer.
            </p>
            <a href="#how" className={`${textLink} mt-5 text-sm`}>
              Set it up
              <Arrow />
            </a>
          </div>
          <div className="border-t border-line py-8 md:border-l md:border-t-0 md:pl-12">
            <h3 className="text-xl font-bold tracking-tight">Hosted MCP</h3>
            <p className="mt-2 max-w-md leading-relaxed text-ink-soft">
              Résumer&apos;s models write it on your account. Add the server to ChatGPT, claude.ai or any MCP client,
              sign in, and you&apos;re done.
            </p>
            <p className="mt-4 break-all text-sm text-ink-muted">{HOSTED_MCP_URL}</p>
            <a href={`${SITE_URL}/mcp`} className={`${textLink} mt-3 text-sm`}>
              Connect the hosted MCP
              <Arrow />
            </a>
          </div>
        </div>
      </div>
    </section>
  )
}

/* ------------------------------------------------------------------ loop */

const LOOP = [
  { title: "Brief", note: "Picks what fits from your profile" },
  { title: "Your model writes", note: "In the agent you already use", agent: true },
  { title: "Résumer checks", note: "Page fit, facts, stray words" },
  { title: "Fix and repeat", note: "Only the lines that failed" },
  { title: "PDF", note: "One page, ready for ATS" },
] as const

export function LoopSection() {
  return (
    <section id="loop" aria-labelledby="loop-heading" className="ag-section border-t border-line">
      <div className="ag-wrap">
        <h2 id="loop-heading" className="ag-h2">
          Your model writes. Résumer checks every line.
        </h2>
        <p className="ag-lede mt-3 max-w-xl">
          Layout is measured, not guessed. If a bullet leaves one stray word on its own line, or a number isn&apos;t in
          your profile, the agent gets the exact line to fix.
        </p>

        <ol className="ag-loop mt-12" aria-label="How a résumé gets built">
          {LOOP.map((step, i) => (
            <li
              key={step.title}
              className={`ag-node ${"agent" in step ? "ag-node-agent" : ""}`}
              style={{ "--i": i } as React.CSSProperties}
            >
              <span className="ag-node-num" aria-hidden="true">
                {i + 1}
              </span>
              <span className="block font-bold tracking-tight text-ink">{step.title}</span>
              <span className="mt-0.5 block text-sm text-ink-muted">{step.note}</span>
            </li>
          ))}
        </ol>
      </div>
    </section>
  )
}

/* ------------------------------------------------------------------ cli */

const COMMANDS = [
  ["resumer profile import cv.pdf", "load an old résumé"],
  ["resumer brief --jd job.md", "start a draft for a job"],
  ["resumer check draft.json", "run every layout check"],
  ["resumer render draft.json --png", "PDF plus page previews"],
  ["resumer generate --jd job.md --cloud", "let Résumer write it"],
  ["resumer sync push", "send it to resumer.buzz"],
] as const

const SKILLS = [
  ["Tailor", "The full loop, from job post to PDF"],
  ["Profile builder", "Turns PDFs and repos into a profile"],
  ["Review", "A last visual check before export"],
] as const

export function CliSection() {
  return (
    <section id="cli" aria-labelledby="cli-heading" className="ag-section border-t border-line">
      <div className="ag-wrap grid gap-10 lg:grid-cols-[0.9fr_1.1fr] lg:gap-20">
        <div>
          <h2 id="cli-heading" className="ag-h2">
            Every tool is also a command
          </h2>
          <p className="ag-lede mt-3">Script it or run it in CI. Every command can print JSON.</p>

          <h3 className="mt-10 text-sm font-bold">Skills that come with it</h3>
          <ul className="mt-3 divide-y divide-line border-y border-line">
            {SKILLS.map(([name, note]) => (
              <li key={name} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5 py-3">
                <span className="font-semibold">{name}</span>
                <span className="text-sm text-ink-muted">{note}</span>
              </li>
            ))}
          </ul>
        </div>

        <div className="ag-terminal self-start overflow-hidden">
          <div className="flex items-center gap-1.5 border-b border-white/[0.07] px-4 py-3" aria-hidden="true">
            <span className="size-2.5 rounded-full bg-white/15" />
            <span className="size-2.5 rounded-full bg-white/15" />
            <span className="size-2.5 rounded-full bg-white/15" />
          </div>
          <ul className="px-4 py-3 font-mono text-[12.5px] sm:px-5 sm:py-4">
            {COMMANDS.map(([cmd, note]) => (
              <li
                key={cmd}
                className="ag-cmd flex flex-col gap-0.5 py-2 sm:flex-row sm:items-baseline sm:justify-between sm:gap-6"
              >
                <span className="whitespace-nowrap text-white/90">
                  <span className="select-none text-[var(--ag-term-ember)]">$ </span>
                  {cmd}
                </span>
                <span className="text-[11.5px] text-white/35"># {note}</span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </section>
  )
}
