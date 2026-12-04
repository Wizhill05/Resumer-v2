import { Cloud, HardDrive, Lock, ShieldAlert } from "lucide-react"
import { SITE_URL } from "@/lib/seo"

export function SyncAndPrivacySection() {
  return (
    <section id="sync-privacy" aria-labelledby="sync-privacy-heading" className="border-t border-line py-16 sm:py-24">
      <div className="mx-auto max-w-6xl px-4 sm:px-6">
        <div className="max-w-2xl">
          <p className="font-mono text-xs font-bold uppercase tracking-[0.18em] text-ember">
            Local-First &amp; Privacy
          </p>
          <h2
            id="sync-privacy-heading"
            className="mt-2.5 text-balance text-3xl font-black tracking-tight text-ink sm:text-4xl"
          >
            Offline by default. Cloud sync only when you ask.
          </h2>
        </div>

        <div className="mt-8 grid grid-cols-1 gap-5 md:grid-cols-3">
          {/* 100% Local Default */}
          <article className="soft-card p-6">
            <div className="flex items-center gap-2.5">
              <HardDrive size={18} className="text-ember" aria-hidden="true" />
              <h3 className="text-base font-bold text-ink">100% local in ~/.resumer/</h3>
            </div>
            <p className="mt-3 text-sm leading-relaxed text-ink-muted">
              Your profile, drafting sessions, tailored JSON, PDFs, and <code className="font-mono text-ink">page-1.png</code> previews live on disk in a <code className="font-mono text-ink">0700</code> SQLite store (<code className="font-mono text-ink">resumer.db</code>). No account needed to tailor locally with your agent or BYOK/Ollama.
            </p>
          </article>

          {/* Optional Cloud Sync */}
          <article className="soft-card p-6">
            <div className="flex items-center gap-2.5">
              <Cloud size={18} className="text-ember" aria-hidden="true" />
              <h3 className="text-base font-bold text-ink">Optional sync &amp; --cloud</h3>
            </div>
            <p className="mt-3 text-sm leading-relaxed text-ink-muted">
              Run <code className="font-mono text-ink">resumer login</code> to link this machine via browser device-code approval (<code className="font-mono text-ink">0600</code> token, revocable anytime in{" "}
              <a href={`${SITE_URL}/account`} className="font-semibold text-ink underline underline-offset-4 hover:text-ember">
                Account settings
              </a>
              ). Sync across devices with <code className="font-mono text-ink">resumer sync</code>, edit in the web UI, or use <code className="font-mono text-ink">--cloud</code> (5 free builds/day; local builds never count against quota).
            </p>
          </article>

          {/* Telemetry */}
          <article className="soft-card p-6">
            <div className="flex items-center gap-2.5">
              <Lock size={18} className="text-ember" aria-hidden="true" />
              <h3 className="text-base font-bold text-ink">Allowlist-only telemetry</h3>
            </div>
            <p className="mt-3 text-sm leading-relaxed text-ink-muted">
              To catch broken installs and layout failures, the CLI sends strictly allowlisted metadata (<code className="font-mono text-ink">command</code>/<code className="font-mono text-ink">tool</code>, <code className="font-mono text-ink">success</code>, <code className="font-mono text-ink">error_code</code>, <code className="font-mono text-ink">duration_ms</code>, OS, Python, agent name).
            </p>
            <div className="mt-3 rounded border border-line bg-app/80 p-2.5 text-xs text-ink-muted">
              <p className="flex items-center gap-1.5 font-semibold text-ink">
                <ShieldAlert size={13} className="text-ember shrink-0" aria-hidden="true" />
                Zero PII or content ever sent
              </p>
              <p className="mt-1">
                No résumé text, profile fields, JDs, names, emails, or paths. Turn off anytime: <code className="font-mono text-ink">resumer telemetry off</code> or <code className="font-mono text-ink">DO_NOT_TRACK=1</code>.
              </p>
            </div>
          </article>
        </div>
      </div>
    </section>
  )
}
