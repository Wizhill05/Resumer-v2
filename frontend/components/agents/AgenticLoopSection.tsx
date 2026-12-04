import { CheckCircle2, Eye, FileSearch, Layers, Sparkles } from "lucide-react"

const LOOP_STEPS = [
  {
    num: "01",
    title: "Build grounded profile",
    badge: "resumer-profile-builder",
    tools: ["profile_get", "import_pdf", "add_experience", "add_project"],
    description:
      "Your agent imports existing résumé PDFs and mines approved local git repos (README, manifests, git shortlog, benchmarks) into ~/.resumer/resumer.db with metric provenance.",
    icon: FileSearch,
  },
  {
    num: "02",
    title: "Generate deterministic brief",
    badge: "start_brief",
    tools: ["start_brief", "list_templates"],
    description:
      "Checks profile readiness, picks an ATS template (personal-classic or professional-sans), and computes exact bullet budgets, visible-length windows, and verified source_metrics.",
    icon: Layers,
  },
  {
    num: "03",
    title: "Agent writes with its own model",
    badge: "zero quota",
    tools: ["agent inference"],
    description:
      "Your coding agent tailors the resume_json draft directly inside its own context window. No Resumer API quota consumed, full codebase awareness, and unlimited local iterations.",
    icon: Sparkles,
  },
  {
    num: "04",
    title: "Evaluate & patch surgically",
    badge: "evaluate_draft",
    tools: ["evaluate_draft", "apply_revisions", "detect_orphans"],
    description:
      "Deterministic engine validates schema, factual grounding (proper / larp / super_larp), font sizing, page fill, and 1–3 word trailing orphan lines, returning exact JSON paths to fix.",
    icon: CheckCircle2,
  },
  {
    num: "05",
    title: "Finalize & visually inspect PNG",
    badge: "finalize_resume",
    tools: ["finalize_resume", "render_preview"],
    description:
      "Renders the single-page ATS PDF via WeasyPrint and attaches page-1.png directly to the agent so it visually verifies margins, wrapping, bold balance, and spacing.",
    icon: Eye,
  },
] as const

export function AgenticLoopSection() {
  return (
    <section id="workflow" aria-labelledby="workflow-heading" className="border-t border-line py-16 sm:py-24">
      <div className="mx-auto max-w-6xl px-4 sm:px-6">
        <div className="flex flex-col justify-between gap-6 md:flex-row md:items-end">
          <div className="max-w-2xl">
            <p className="font-mono text-xs font-bold uppercase tracking-[0.18em] text-ember">
              The Agentic Loop
            </p>
            <h2
              id="workflow-heading"
              className="mt-2.5 text-balance text-3xl font-black tracking-tight text-ink sm:text-4xl"
            >
              LLM creativity where it helps. Deterministic layout everywhere else.
            </h2>
          </div>
          <p className="max-w-md text-sm leading-relaxed text-ink-muted">
            Your agent writes the prose; <code className="font-mono text-ink">resumer-core</code> enforces page fit, font bounds, orphan detection, and factual grounding before rendering the PDF.
          </p>
        </div>

        <div className="mt-10 grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]">
          {/* 5-step pipeline */}
          <ol className="divide-y divide-line overflow-hidden rounded-md border border-line bg-paper shadow-soft">
            {LOOP_STEPS.map(({ num, title, badge, tools, description, icon: Icon }) => (
              <li key={num} className="flex gap-4 p-5 sm:gap-5 sm:p-6">
                <div className="flex flex-col items-center gap-2 pt-0.5">
                  <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded border border-line-strong bg-app font-mono text-xs font-bold text-ink">
                    {num}
                  </span>
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <Icon size={15} className="text-ember shrink-0" aria-hidden="true" />
                    <h3 className="text-base font-bold text-ink">{title}</h3>
                    <span className="rounded border border-line bg-ember-tint/60 px-2 py-0.5 font-mono text-[11px] font-semibold text-ember">
                      {badge}
                    </span>
                  </div>
                  <p className="mt-1.5 text-sm leading-relaxed text-ink-muted">{description}</p>
                  <div className="mt-2.5 flex flex-wrap gap-1.5">
                    {tools.map((tool) => (
                      <code
                        key={tool}
                        className="rounded border border-line bg-app px-2 py-0.5 font-mono text-[11px] text-ink-soft"
                      >
                        {tool}
                      </code>
                    ))}
                  </div>
                </div>
              </li>
            ))}
          </ol>

          {/* Deterministic feedback preview */}
          <div className="flex flex-col justify-between overflow-hidden rounded-md border border-line-strong bg-zinc-950 text-zinc-100 shadow-soft dark:bg-black/80">
            <div className="flex items-center justify-between border-b border-zinc-800 px-4 py-3">
              <div className="flex items-center gap-2 font-mono text-xs text-zinc-300">
                <span className="h-2 w-2 rounded-full bg-ember" aria-hidden="true" />
                <span>stdio MCP · resumer</span>
              </div>
              <span className="font-mono text-[11px] text-zinc-500">deterministic check</span>
            </div>

            <div className="space-y-4 p-4 font-mono text-xs leading-relaxed sm:p-5">
              <div>
                <p className="text-zinc-500">{"// 1. Agent submits draft to evaluate_draft"}</p>
                <pre className="mt-1.5 overflow-x-auto text-zinc-200">{`{
  "status": "needs_revision",
  "layout": { "page_count": 1, "font_pt": 10.2, "fill": 0.94 },
  "issues": [
    {
      "path": "experiences[0].bullet_points[1]",
      "code": "trailing_orphan",
      "message": "2-word orphan line ('via Redis.'); trim 2-4 words."
    }
  ],
  "submissions_left": 5
}`}</pre>
              </div>

              <div className="border-t border-zinc-800 pt-4">
                <p className="text-zinc-500">{"// 2. Agent patches only that path"}</p>
                <pre className="mt-1.5 overflow-x-auto text-emerald-300">{`apply_revisions(generation_id, [
  {
    "path": "experiences[0].bullet_points[1]",
    "text": "Cut p99 API latency **38%** via Redis read caching."
  }
]) -> { "status": "ready" }`}</pre>
              </div>

              <div className="border-t border-zinc-800 pt-4">
                <p className="text-zinc-500">{"// 3. Finalize & inspect page-1.png"}</p>
                <pre className="mt-1.5 overflow-x-auto text-amber-200">{`finalize_resume(generation_id)
-> ~/.resumer/generations/8f2a.../resume.pdf
render_preview(generation_id)
-> attaches page-1.png for visual sign-off`}</pre>
              </div>
            </div>

            <div className="border-t border-zinc-800 bg-zinc-900/70 px-4 py-3 text-xs text-zinc-400">
              Same engine that powers <span className="text-zinc-200 font-semibold">resumer.buzz</span> — now running locally with zero round-trips.
            </div>
          </div>
        </div>
      </div>
    </section>
  )
}
