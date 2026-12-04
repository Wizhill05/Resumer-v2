import { BookOpen, Cpu, FileCode2, FolderGit2, ScanEye, TerminalSquare } from "lucide-react"

const BUNDLED_SKILLS = [
  {
    name: "resumer-tailor",
    summary: "End-to-end job tailoring loop with strict grounding.",
    details:
      "Walks your agent through profile_get -> start_brief -> evaluate_draft -> apply_revisions -> finalize_resume -> render_preview. Enforces proper/larp/super_larp metric rules and treats job descriptions as untrusted data.",
    icon: BookOpen,
  },
  {
    name: "resumer-profile-builder",
    summary: "Mines local git repos & PDFs into ~/.resumer/.",
    details:
      "Uses import_pdf plus read-only git inspection (README, manifests, git shortlog, tests/benchmarks) to build your canonical profile with source provenance. Always asks before scanning outside cwd.",
    icon: FolderGit2,
  },
  {
    name: "resumer-review",
    summary: "Pre-finalize PNG & orphan layout audit.",
    details:
      "Runs detect_orphans and render_preview to catch 1-3 word trailing orphans, page-2 spillover, inconsistent date formatting, bold imbalance, or header clipping before finalizing.",
    icon: ScanEye,
  },
] as const

const MCP_TOOLS = [
  "profile_get",
  "profile_update",
  "import_pdf",
  "add_experience",
  "add_project",
  "list_templates",
  "start_brief",
  "evaluate_draft",
  "apply_revisions",
  "detect_orphans",
  "finalize_resume",
  "render_preview",
  "sync_status",
  "sync_push",
  "sync_pull",
  "doctor",
] as const

export function SkillsAndInterfacesSection() {
  return (
    <section id="skills-cli" aria-labelledby="skills-cli-heading" className="border-t border-line bg-paper/50 py-16 sm:py-24 dark:bg-zinc-900/30">
      <div className="mx-auto max-w-6xl px-4 sm:px-6">
        {/* Bundled Skills */}
        <div className="max-w-2xl">
          <p className="font-mono text-xs font-bold uppercase tracking-[0.18em] text-ember">
            Bundled Skills
          </p>
          <h2
            id="skills-cli-heading"
            className="mt-2.5 text-balance text-3xl font-black tracking-tight text-ink sm:text-4xl"
          >
            Three skills installed with your MCP config.
          </h2>
          <p className="mt-3 text-sm leading-relaxed text-ink-muted">
            <code className="font-mono text-ink">resumer setup</code> installs the <code className="font-mono text-ink">SKILL.md</code> playbooks alongside your MCP server entry so any compatible coding agent follows the exact verification loop automatically.
          </p>
        </div>

        <div className="mt-8 grid grid-cols-1 gap-4 md:grid-cols-3">
          {BUNDLED_SKILLS.map(({ name, summary, details, icon: Icon }) => (
            <article key={name} className="soft-card flex flex-col justify-between p-5 sm:p-6">
              <div>
                <div className="flex items-center gap-2.5">
                  <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded border border-line bg-ember-tint text-ember">
                    <Icon size={16} aria-hidden="true" />
                  </span>
                  <h3 className="font-mono text-sm font-bold text-ink">{name}</h3>
                </div>
                <p className="mt-3 text-sm font-semibold text-ink">{summary}</p>
                <p className="mt-2 text-xs leading-relaxed text-ink-muted">{details}</p>
              </div>
            </article>
          ))}
        </div>

        {/* Dual Interface: MCP + --json CLI */}
        <div className="mt-14 grid grid-cols-1 gap-5 lg:grid-cols-2">
          {/* Stdio MCP */}
          <div className="soft-card p-6">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Cpu size={17} className="text-ember" aria-hidden="true" />
                <h3 className="text-lg font-bold text-ink">Local Stdio MCP</h3>
              </div>
              <code className="rounded border border-line bg-app px-2 py-0.5 font-mono text-xs text-ink-soft">
                resumer mcp
              </code>
            </div>
            <p className="mt-2 text-sm leading-relaxed text-ink-muted">
              One tool registry exposed over stdio FastMCP. Needs no open ports, no OAuth dance, and no remote server round-trips for local builds.
            </p>

            <div className="mt-4 flex flex-wrap gap-1.5">
              {MCP_TOOLS.map((tool) => (
                <code
                  key={tool}
                  className="rounded border border-line bg-app px-2 py-1 font-mono text-[11px] font-medium text-ink"
                >
                  {tool}
                </code>
              ))}
            </div>

            <div className="mt-5 rounded border border-line bg-app/70 p-3.5 text-xs text-ink-muted">
              <p className="font-semibold text-ink">Plugin manifests included</p>
              <p className="mt-1 font-mono text-[11px]">
                resumer setup --export-plugin &#123;claude,codex,cursor&#125; ./plugin-dir
              </p>
            </div>
          </div>

          {/* Direct CLI with --json & BYOK / --cloud */}
          <div className="soft-card p-6">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <TerminalSquare size={17} className="text-ember" aria-hidden="true" />
                <h3 className="text-lg font-bold text-ink">Direct CLI (<code className="font-mono">--json</code> everywhere)</h3>
              </div>
              <code className="rounded border border-line bg-app px-2 py-0.5 font-mono text-xs text-ink-soft">
                resumer
              </code>
            </div>
            <p className="mt-2 text-sm leading-relaxed text-ink-muted">
              Every registry tool is also scriptable from your shell. Run standalone with your own API key or local Ollama, or pass <code className="font-mono text-ink">--cloud</code> for 5 free hosted builds/day.
            </p>

            <div className="mt-4 space-y-2.5 rounded-md border border-line-strong bg-zinc-950 p-4 font-mono text-xs text-zinc-100 dark:bg-black/70">
              <div>
                <p className="text-zinc-500"># BYOK (Anthropic / OpenAI / Gemini) or local Ollama</p>
                <p className="mt-0.5 text-zinc-100">resumer generate --jd job.txt</p>
                <p className="text-zinc-400">resumer generate --jd job.txt --model ollama:llama3.3</p>
              </div>
              <div className="border-t border-zinc-800 pt-2.5">
                <p className="text-zinc-500"># Hosted pipeline fallback (5 free builds/day)</p>
                <p className="mt-0.5 text-amber-200">resumer generate --jd job.txt --cloud -o out.pdf</p>
              </div>
              <div className="border-t border-zinc-800 pt-2.5">
                <p className="text-zinc-500"># Deterministic primitives for scripts &amp; CI</p>
                <p className="mt-0.5 text-zinc-300">resumer brief --jd job.txt --json</p>
                <p className="text-zinc-300">resumer check draft.json &amp;&amp; resumer render draft.json -o out.pdf --png</p>
              </div>
            </div>

            <p className="mt-3 flex items-center gap-1.5 text-xs text-ink-muted">
              <FileCode2 size={13} className="shrink-0 text-ember" aria-hidden="true" />
              <span>
                Auto-detects <code className="font-mono">ANTHROPIC_API_KEY</code>, <code className="font-mono">OPENAI_API_KEY</code>, <code className="font-mono">GEMINI_API_KEY</code>, or <code className="font-mono">OLLAMA_HOST</code>.
              </span>
            </p>
          </div>
        </div>
      </div>
    </section>
  )
}
